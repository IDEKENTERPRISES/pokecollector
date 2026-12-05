"""Vet an uploaded SQL dump before it is handed to ``psql``.

``psql -f`` is a scripting language, not just a SQL client, and SQL itself can run code
and read files. The app only ever needs to restore dumps that ``pg_dump`` wrote for it,
so this accepts exactly that shape and nothing else:

* No backslash anywhere outside ``COPY ... FROM stdin`` data blocks, apart from the
  ``\\restrict`` / ``\\unrestrict`` lines newer ``pg_dump`` versions emit. Rejecting every
  backslash (rather than only recognising meta-commands) means string-escape rules,
  ``E''`` strings and client-encoding tricks cannot matter.
* No dollar quoting, ``U&`` escapes or ``:variable`` interpolation.
* Every statement must be one of the forms a dump of this app's schema contains: a short
  list of ``SET`` names, ``pg_dump``'s ``set_config``/``setval`` calls, ``DROP``/``CREATE``/
  ``ALTER`` of tables, sequences, indexes and enum types, ``COMMENT``, the app's
  extensions and a strictly formed ``COPY ... FROM stdin``. Views, ``CREATE ... AS``
  queries, functions, triggers, rules, roles, grants, ``DO`` blocks and every other form
  are refused.
* Function calls are allowlisted, wherever they appear. Any ``name(`` that is not a SQL
  keyword, a type, a table being defined or referenced, or one of the few functions the
  schema uses is refused, and so is the ``value.function`` way of calling one.
* No ``pg_*`` / ``lo_*`` / ``dblink*`` identifiers and no ``SELECT`` inside other statements.

Quotes and comments are tracked the way ``psql`` tracks them, so a ``COPY`` line hidden
inside a string cannot switch the checker into "data" mode while ``psql`` still sees
commands.

This is defence in depth. Restoring a dump you do not trust is still not safe, which is
why the endpoint also asks for the admin's password and why the database role should not
be a superuser (docs/DEPLOYMENT.md).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


class RestoreSqlRejected(ValueError):
    """The dump contains something other than plain ``pg_dump`` output."""


@dataclass
class DumpSummary:
    """What an accepted dump does, as far as the restore needs to know."""

    created_tables: set[str] = field(default_factory=set)
    dropped_tables: set[str] = field(default_factory=set)
    # 1-based numbers of the lines holding an ``... OWNER TO role;`` statement. The restore
    # blanks them, so restored objects belong to whichever role restores them.
    owner_lines: set[int] = field(default_factory=set)


_IDENT = re.compile(r"[A-Za-z_\x80-\xff][A-Za-z0-9_$\x80-\xff]*")
_NUMBER = re.compile(r"[0-9]+(\.[0-9]*)?([eE][+-]?[0-9]+)?")
_RESTRICT_LINE = re.compile(r"^\\(restrict|unrestrict) [A-Za-z0-9]+\s*$")
_OWNER_LINE = re.compile(
    r'^ALTER (TABLE|SEQUENCE|TYPE|SCHEMA) [^;\'$]*? OWNER TO ("[^";]+"|[A-Za-z0-9_]+);\s*$'
)

# The only COPY form pg_dump writes: one line, optional column list, stdin source.
_COPY_STDIN = re.compile(r'^COPY (PUBLIC\.)?[A-Z0-9_"]+( \([A-Z0-9_", ]*\))? FROM STDIN$')

_SET_NAMES = (
    "CHECK_FUNCTION_BODIES|CLIENT_ENCODING|CLIENT_MIN_MESSAGES|DEFAULT_TABLE_ACCESS_METHOD|"
    "DEFAULT_TABLESPACE|DEFAULT_WITH_OIDS|ESCAPE_STRING_WARNING|IDLE_IN_TRANSACTION_SESSION_TIMEOUT|"
    "LOCK_TIMEOUT|ROW_SECURITY|STANDARD_CONFORMING_STRINGS|STATEMENT_TIMEOUT|TRANSACTION_TIMEOUT|XMLOPTION"
)
_NAME = r'(?:PUBLIC\.)?(?:[A-Z_][A-Z0-9_$]*|"X")'
_BARE = r'(?:[A-Z_][A-Z0-9_$]*|"X")'
_TABLE_PREFIX = rf"ALTER TABLE (?:IF EXISTS )?(?:ONLY )?{_NAME} "

# Matched against the statement with strings and quoted names blanked, upper-cased.
_ALLOWED_STATEMENTS = [
    re.compile(rf"^SET (?:{_SET_NAMES}) (?:=|TO) (?:''|[A-Z0-9_]+)$"),
    re.compile(rf"^DROP (?:TABLE|SEQUENCE|INDEX|TYPE) (?:IF EXISTS )?{_NAME}$"),
    # pg_dump --clean --if-exists drops the extensions it is about to recreate.
    re.compile(r"^DROP EXTENSION IF EXISTS (?:UNACCENT|PG_TRGM)$"),
    re.compile(rf"^CREATE (?:UNLOGGED )?TABLE {_NAME} ?\(.*\)$"),
    re.compile(rf"^CREATE SEQUENCE {_NAME}(?: (?:AS (?:SMALLINT|INTEGER|BIGINT)|START WITH -?\d+|"
               r"INCREMENT BY -?\d+|NO MINVALUE|NO MAXVALUE|MINVALUE -?\d+|MAXVALUE -?\d+|CACHE \d+|NO CYCLE|CYCLE))*$"),
    re.compile(rf"^CREATE (?:UNIQUE )?INDEX {_BARE} ON (?:ONLY )?{_NAME} USING (?:BTREE|GIN|GIST|HASH|BRIN) ?\(.*$"),
    re.compile(rf"^CREATE TYPE {_NAME} AS ENUM ?\(.*\)$"),
    re.compile(r"^CREATE EXTENSION (?:IF NOT EXISTS )?(?:UNACCENT|PG_TRGM|PLPGSQL)(?: WITH SCHEMA PUBLIC| WITH SCHEMA PG_CATALOG)?$"),
    re.compile(rf"^{_TABLE_PREFIX}DROP CONSTRAINT (?:IF EXISTS )?{_BARE}$"),
    re.compile(rf"^{_TABLE_PREFIX}ALTER COLUMN {_BARE} DROP DEFAULT$"),
    re.compile(rf"^{_TABLE_PREFIX}ALTER COLUMN {_BARE} SET DEFAULT .+$"),
    re.compile(rf"^{_TABLE_PREFIX}ADD CONSTRAINT {_BARE} (?:PRIMARY KEY|UNIQUE|FOREIGN KEY|CHECK|EXCLUDE)\b.*$"),
    re.compile(rf"^ALTER SEQUENCE (?:IF EXISTS )?{_NAME} OWNED BY (?:{_NAME}\.{_BARE}|NONE)$"),
    re.compile(
        r"^COMMENT ON (?:EXTENSION|TABLE|COLUMN|INDEX|SEQUENCE|CONSTRAINT|TYPE|SCHEMA) "
        r'(?:[A-Z0-9_$."]| ON )+ IS (?:\'\'|NULL)$'
    ),
]
_OWNER_STATEMENT = re.compile(
    rf'^ALTER (?:TABLE|SEQUENCE|TYPE|SCHEMA) {_NAME} OWNER TO (?:[A-Z0-9_]+|"X")$'
)

# The two SELECTs pg_dump writes, matched against the statement as written.
_ALLOWED_SELECTS = [
    re.compile(r"^SELECT pg_catalog\.set_config\('search_path', '', false\)$"),
    re.compile(r"^SELECT pg_catalog\.setval\('(?:public\.)?[A-Za-z0-9_\"]+', [0-9]+, (?:true|false)\)$"),
]

# Words that may stand directly before "(" without being a function call.
_KEYWORDS_BEFORE_PAREN = {
    "all", "and", "any", "array", "as", "between", "case", "check", "default", "distinct", "else",
    "enum", "identity", "ilike", "in", "include", "is", "key", "like", "not", "or", "some", "then",
    "unique", "when", "where", "with",
    # type names with a length or precision
    "bit", "char", "character", "decimal", "float", "interval", "numeric", "time", "timestamp",
    "varchar", "varying",
}
# The only functions a dump of this schema may call (defaults and CHECK constraints).
_ALLOWED_FUNCTIONS = {
    "btrim", "char_length", "coalesce", "greatest", "least", "length", "lower", "nextval", "now",
    "nullif", "upper",
}
_INDEX_METHODS = {"btree", "gin", "gist", "hash", "brin"}

_SAFE_IDENT_EXACT = {"pg_catalog", "pg_temp", "pg_trgm"}
_BANNED_IDENT_PREFIXES = ("pg_", "lo_", "dblink")
_BANNED_WORDS = {"program", "information_schema"}
# Query keywords: nothing pg_dump writes outside its two SELECT lines needs them.
_BANNED_UNQUOTED_WORDS = {"select", "execute", "perform", "values"}
_CLIENT_ENCODING = re.compile(r"^SET client_encoding (=|TO) '(UTF8|UTF-8|SQL_ASCII|LATIN1)'$", re.I)


def _check_identifier(name: str, line_no: int) -> None:
    lowered = name.lower()
    if lowered in _BANNED_WORDS:
        raise RestoreSqlRejected(f"line {line_no}: '{name}' is not allowed in a restore file")
    if lowered in _SAFE_IDENT_EXACT:
        return
    if lowered.startswith(_BANNED_IDENT_PREFIXES):
        raise RestoreSqlRejected(f"line {line_no}: '{name}' is not allowed in a restore file")


def _utf8(name: str) -> str:
    return name.encode("latin-1").decode("utf-8", "replace")


# A token is (kind, value): kind is "word" (value lower-cased), "quoted" (a "quoted name",
# value as written), "string", "number" or "punct".
Token = tuple[str, str]

_NAME_KINDS = ("word", "quoted")


def _name_at(tokens: list[Token], index: int) -> tuple[str | None, str, int]:
    """Read ``[schema.]name`` starting at ``index``: (schema, name, index after it)."""
    schema = None
    name = tokens[index][1]
    index += 1
    if index + 1 < len(tokens) and tokens[index] == ("punct", "."):
        schema, name = name, tokens[index + 1][1]
        index += 2
    return schema, _utf8(name), index


def _check_calls(tokens: list[Token], line_no: int) -> None:
    """Refuse every function call that is not on the allowlist, in any spelling."""
    created_name_at = None
    words = [value if kind == "word" else None for kind, value in tokens]
    if words[:2] == ["create", "table"]:
        created_name_at = 2
    elif words[:3] == ["create", "unlogged", "table"]:
        created_name_at = 3
    elif words[:2] == ["create", "type"]:
        created_name_at = 2

    for index, (kind, value) in enumerate(tokens):
        if (kind, value) == ("punct", "."):
            # Only schema.name / table.column: "(value).function" also calls a function.
            before = tokens[index - 1][0] if index else None
            after = tokens[index + 1][0] if index + 1 < len(tokens) else None
            if before not in _NAME_KINDS or after not in _NAME_KINDS:
                raise RestoreSqlRejected(f"line {line_no}: this expression is not allowed in a restore file")
            continue
        if (kind, value) != ("punct", "(") or not index or tokens[index - 1][0] not in _NAME_KINDS:
            continue

        # The name in front of "(", with its qualifiers.
        start = index - 1
        while start >= 2 and tokens[start - 1] == ("punct", ".") and tokens[start - 2][0] in _NAME_KINDS:
            start -= 2
        parts = tokens[start:index:2]
        name_kind, name = parts[-1]
        qualifiers = [part[1] for part in parts[:-1]]
        previous = words[start - 1] if start else None

        if len(parts) == 1 and name_kind == "word" and name in _KEYWORDS_BEFORE_PAREN:
            continue
        if start == created_name_at or previous == "references":
            continue
        if previous == "using" and len(parts) == 1 and name in _INDEX_METHODS:
            continue
        # "CREATE ... INDEX ... ON t USING m (" is covered above; a call has nothing else left.
        if name in _ALLOWED_FUNCTIONS and qualifiers in ([], ["pg_catalog"]):
            continue
        raise RestoreSqlRejected(
            f"line {line_no}: calling '{_utf8(name)[:60]}' is not allowed in a restore file"
        )


def _check_single_action(tokens: list[Token], line_no: int) -> None:
    """ALTER TABLE takes a comma-separated list of actions; pg_dump writes one."""
    depth = 0
    for token in tokens:
        if token == ("punct", "("):
            depth += 1
        elif token == ("punct", ")"):
            depth -= 1
        elif token == ("punct", ",") and depth == 0:
            raise RestoreSqlRejected(f"line {line_no}: only one change per ALTER statement is allowed")


def _check_create_table_ends_with_columns(tokens: list[Token], line_no: int) -> None:
    """``CREATE TABLE name ( ... )`` and nothing after it (so no ``AS query``)."""
    depth = 0
    for index, token in enumerate(tokens):
        if token == ("punct", "("):
            depth += 1
        elif token == ("punct", ")"):
            depth -= 1
            if depth == 0 and index != len(tokens) - 1:
                raise RestoreSqlRejected(f"line {line_no}: this CREATE TABLE form is not allowed in a restore file")


class _Scanner:
    def __init__(self) -> None:
        self.block_comment_depth = 0
        self.in_single = False
        self.in_double = False
        self.double_chars: list[str] = []
        self.in_copy_data = False
        self.summary = DumpSummary()
        self.owner_line_candidate: int | None = None
        self._reset_statement()

    def _reset_statement(self) -> None:
        self.shape: list[str] = []  # strings and quoted names blanked
        self.raw: list[str] = []  # as written, comments removed
        self.tokens: list[Token] = []
        self.paren_depth = 0
        self.statement_line = 0

    @property
    def has_statement(self) -> bool:
        return bool(self.tokens)

    # -- statements -----------------------------------------------------------------

    def _finish_statement(self, line_no: int) -> bool:
        """Validate the completed statement. Returns True if COPY data follows."""
        text = " ".join("".join(self.shape).split()).upper()
        raw = " ".join("".join(self.raw).split())
        tokens, line, depth = self.tokens, self.statement_line, self.paren_depth
        self._reset_statement()
        if not tokens:
            return False
        if depth:
            raise RestoreSqlRejected(f"line {line}: unbalanced parentheses")

        def refuse():
            # Strings are blanked in `text`, so this shows the statement's shape (keywords
            # and object names) without echoing any data.
            return RestoreSqlRejected(f"line {line}: this statement is not allowed in a restore file: {text[:90]}")

        if text.startswith("SELECT "):
            if any(pattern.match(raw) for pattern in _ALLOWED_SELECTS):
                return False
            raise refuse()
        if any(kind == "word" and value in _BANNED_UNQUOTED_WORDS for kind, value in tokens):
            raise refuse()
        if _COPY_STDIN.match(text):
            return True
        if _OWNER_STATEMENT.match(text):
            if self.owner_line_candidate != line or line != line_no:
                raise refuse()
            self.summary.owner_lines.add(line)
            return False
        if text.startswith("SET CLIENT_ENCODING") and not _CLIENT_ENCODING.match(raw):
            raise RestoreSqlRejected(f"line {line}: unsupported client_encoding")
        if not any(pattern.match(text) for pattern in _ALLOWED_STATEMENTS):
            raise refuse()

        _check_calls(tokens, line)
        words = [value for _, value in tokens]
        if words[0] == "alter":
            _check_single_action(tokens, line)
        if words[0] in ("create", "drop") and "table" in words[1:3]:
            index = words.index("table") + 1
            while words[index] in ("if", "exists"):
                index += 1
            _, name, _ = _name_at(tokens, index)
            if words[0] == "create":
                _check_create_table_ends_with_columns(tokens, line)
                self.summary.created_tables.add(name)
            else:
                self.summary.dropped_tables.add(name)
        return False

    def _add(self, shape: str, raw: str, token: Token | None, line_no: int) -> None:
        if token is not None:
            if not self.tokens:
                self.statement_line = line_no
            self.tokens.append(token)
        self.shape.append(shape)
        self.raw.append(raw)

    # -- one line of non-COPY text --------------------------------------------------

    def feed_line(self, line: str, line_no: int) -> None:
        if "\x00" in line:
            raise RestoreSqlRejected(f"line {line_no}: binary data is not allowed in a restore file")

        at_boundary = (
            not self.has_statement and not self.in_single and not self.in_double and self.block_comment_depth == 0
        )
        if at_boundary and _RESTRICT_LINE.match(line):
            return
        self.owner_line_candidate = line_no if at_boundary and _OWNER_LINE.match(line) else None

        index = 0
        length = len(line)
        copy_follows = False
        while index < length:
            char = line[index]
            if char == "\\":
                raise RestoreSqlRejected(
                    f"line {line_no}: psql commands (backslash) are not allowed in a restore file"
                )

            if self.block_comment_depth:
                if line.startswith("/*", index):
                    self.block_comment_depth += 1
                    index += 2
                elif line.startswith("*/", index):
                    self.block_comment_depth -= 1
                    index += 2
                else:
                    index += 1
                continue

            if self.in_single:
                self.raw.append(char)
                if char == "'":
                    if line.startswith("''", index):
                        self.raw.append("'")
                        index += 2
                        continue
                    self.in_single = False
                index += 1
                continue

            if self.in_double:
                self.raw.append(char)
                if char == '"':
                    if line.startswith('""', index):
                        self.raw.append('"')
                        self.double_chars.append('"')
                        index += 2
                        continue
                    self.in_double = False
                    name = "".join(self.double_chars)
                    _check_identifier(name, line_no)
                    self.tokens.append(("quoted", name))
                    self.double_chars = []
                else:
                    self.double_chars.append(char)
                index += 1
                continue

            # Normal state.
            if line.startswith("--", index):
                # psql ends a line comment at a carriage return as well as at a newline.
                end = line.find("\r", index)
                end = length if end < 0 else end
                if "\\" in line[index:end]:
                    raise RestoreSqlRejected(f"line {line_no}: backslashes are not allowed in a restore file")
                self._add(" ", " ", None, line_no)
                index = end
                continue
            if line.startswith("/*", index):
                self.block_comment_depth = 1
                self._add(" ", " ", None, line_no)
                index += 2
                continue
            if char == "'":
                self.in_single = True
                self._add("''", "'", ("string", ""), line_no)
                index += 1
                continue
            if char == '"':
                self.in_double = True
                self.double_chars = []
                if not self.tokens:
                    self.statement_line = line_no
                self.shape.append('"x"')
                self.raw.append('"')
                index += 1
                continue
            ident = _IDENT.match(line, index)
            if ident:
                word = ident.group(0)
                _check_identifier(word, line_no)
                if word.lower() == "u" and line.startswith("&", ident.end()):
                    raise RestoreSqlRejected(f"line {line_no}: Unicode escapes are not allowed in a restore file")
                self._add(word, word, ("word", word.lower()), line_no)
                index = ident.end()
                continue
            number = _NUMBER.match(line, index)
            if number:
                self._add(number.group(0), number.group(0), ("number", number.group(0)), line_no)
                index = number.end()
                continue
            if char == "$":
                raise RestoreSqlRejected(f"line {line_no}: dollar quoting is not allowed in a restore file")
            if char == ":":
                if not line.startswith("::", index):
                    raise RestoreSqlRejected(f"line {line_no}: psql variables are not allowed in a restore file")
                self._add("::", "::", ("punct", "::"), line_no)
                index += 2
                continue
            if char == ";":
                if self.paren_depth:
                    raise RestoreSqlRejected(f"line {line_no}: unbalanced parentheses")
                is_copy = self._finish_statement(line_no)
                if is_copy:
                    if line[index + 1:].strip():
                        raise RestoreSqlRejected(f"line {line_no}: unexpected text after COPY")
                    copy_follows = True
                index += 1
                continue
            if char == "(":
                self.paren_depth += 1
            elif char == ")":
                self.paren_depth -= 1
                if self.paren_depth < 0:
                    raise RestoreSqlRejected(f"line {line_no}: unbalanced parentheses")
            self._add(char, char, None if char.isspace() else ("punct", char), line_no)
            index += 1

        if copy_follows:
            self.in_copy_data = True


def check_restore_sql(path: str | Path) -> DumpSummary:
    """Raise ``RestoreSqlRejected`` unless the file looks like plain ``pg_dump`` output.

    Returns what the dump creates and drops, for the restore to act on.
    """
    scanner = _Scanner()
    line_no = 0
    with open(path, "rb") as handle:
        for raw_line in handle:
            line_no += 1
            line = raw_line.decode("latin-1")
            if scanner.in_copy_data:
                if line.startswith("\\."):
                    if line[2:].strip():
                        raise RestoreSqlRejected(f"line {line_no}: unexpected text after the end of COPY data")
                    scanner.in_copy_data = False
                continue
            scanner.feed_line(line, line_no)

    if scanner.in_copy_data:
        raise RestoreSqlRejected("the file ends inside a COPY data block")
    if scanner.in_single or scanner.in_double or scanner.block_comment_depth:
        raise RestoreSqlRejected("the file ends inside an unterminated quote or comment")
    if scanner.has_statement:
        raise RestoreSqlRejected("the file ends in the middle of a statement")
    return scanner.summary


def write_without_owner_lines(source: str | Path, destination: str | Path, owner_lines: set[int]) -> None:
    """Copy a checked dump, turning each ``OWNER TO`` line into an empty line."""
    with open(source, "rb") as origin, open(destination, "wb") as target:
        for number, line in enumerate(origin, start=1):
            target.write(b"\n" if number in owner_lines else line)
