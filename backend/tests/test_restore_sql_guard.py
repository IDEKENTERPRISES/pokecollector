import os
import tempfile
import unittest

from services.restore_sql_guard import RestoreSqlRejected, check_restore_sql, write_without_owner_lines

# Shaped like real `pg_dump --clean --if-exists` output (PostgreSQL 18).
REAL_DUMP = r"""--
-- PostgreSQL database dump
--

\restrict AbC123xyz

-- Dumped from database version 18.0
SET statement_timeout = 0;
SET lock_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET row_security = off;

ALTER TABLE IF EXISTS ONLY public.collection DROP CONSTRAINT IF EXISTS collection_card_id_fkey;
DROP INDEX IF EXISTS public.idx_collection_grouping;
DROP TABLE IF EXISTS public.collection;
DROP SEQUENCE IF EXISTS public.collection_id_seq;
DROP EXTENSION IF EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public;
COMMENT ON EXTENSION unaccent IS 'text search dictionary that removes accents';

SET default_tablespace = '';
SET default_table_access_method = heap;

CREATE TABLE public.collection (
    id integer NOT NULL,
    card_id character varying,
    quantity integer DEFAULT 1,
    variant character varying DEFAULT 'Normal'::character varying NOT NULL,
    added_at timestamp without time zone DEFAULT now(),
    CONSTRAINT ck_collection_variant CHECK (((variant)::text = ANY ((ARRAY['Normal'::character varying, 'Holo'::character varying])::text[])))
);

ALTER TABLE public.collection OWNER TO pokemon;

CREATE SEQUENCE public.collection_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.collection_id_seq OWNED BY public.collection.id;
ALTER TABLE ONLY public.collection ALTER COLUMN id SET DEFAULT nextval('public.collection_id_seq'::regclass);

COPY public.collection (id, card_id, quantity, variant, added_at) FROM stdin;
1	sv1-25_en	2	Normal	2025-03-04 21:15:00
2	sv1-26_en	1	Holo	\N
3	note with an escaped backslash \\ and tab\there	1	Normal	\N
\.

SELECT pg_catalog.setval('public.collection_id_seq', 3, true);

ALTER TABLE ONLY public.collection
    ADD CONSTRAINT collection_pkey PRIMARY KEY (id);

CREATE INDEX idx_collection_grouping ON public.collection USING btree (card_id, variant);
CREATE INDEX idx_cards_dex_ids ON public.cards USING gin (dex_ids);
CREATE INDEX idx_collection_open ON public.collection USING btree (card_id) WHERE (quantity IS NULL);

ALTER TABLE ONLY public.collection
    ADD CONSTRAINT collection_card_id_fkey FOREIGN KEY (card_id) REFERENCES public.cards(id) ON DELETE SET NULL;

\unrestrict AbC123xyz
"""


class RestoreSqlGuardTests(unittest.TestCase):
    def _check(self, sql: str, encoding: str = "utf-8"):
        handle = tempfile.NamedTemporaryFile("wb", suffix=".sql", delete=False)
        try:
            handle.write(sql.encode(encoding))
            handle.close()
            return check_restore_sql(handle.name)
        finally:
            os.unlink(handle.name)

    def assertRejected(self, sql: str, fragment: str | None = None):
        with self.assertRaises(RestoreSqlRejected) as raised:
            self._check(sql)
        if fragment:
            self.assertIn(fragment, str(raised.exception))

    def test_accepts_a_real_pg_dump(self):
        self._check(REAL_DUMP)

    def test_accepts_copy_data_containing_backslashes_and_statement_lookalikes(self):
        self._check(
            "COPY public.cards (id, name) FROM stdin;\n"
            "1\t\\! not a command, just data\n"
            "2\tDROP TABLE users;\n"
            "\\.\n"
        )

    # -- psql meta-commands -------------------------------------------------------

    def test_rejects_shell_escape(self):
        self.assertRejected("SET statement_timeout = 0;\n\\! id\n", "backslash")

    def test_rejects_shell_escape_mid_line(self):
        self.assertRejected("SET statement_timeout = 0; \\! id\n", "backslash")

    def test_rejects_other_meta_commands(self):
        for command in (r"\copy x from '/etc/passwd'", r"\i /tmp/x.sql", r"\o |sh", r"\gexec", r"\set"):
            with self.subTest(command=command):
                self.assertRejected(f"{command}\n")

    def test_rejects_forged_restrict_lines_with_extra_content(self):
        self.assertRejected("\\restrict abc; \\! id\n")
        self.assertRejected("\\restrict abc\n\\! id\n")

    def test_copy_line_hidden_in_a_string_does_not_switch_to_data_mode(self):
        self.assertRejected(
            "SET search_path = '\n"
            "COPY public.cards (id) FROM stdin;\n"
            "';\n"
            "\\! id\n"
        )

    def test_copy_line_hidden_in_a_comment_does_not_switch_to_data_mode(self):
        self.assertRejected(
            "/*\nCOPY public.cards (id) FROM stdin;\n*/\n\\! id\n"
        )

    def test_copy_line_hidden_in_dollar_quote_does_not_switch_to_data_mode(self):
        self.assertRejected(
            "COMMENT ON TABLE public.cards IS $x$\n"
            "COPY public.cards (id) FROM stdin;\n"
            "$x$;\n"
            "\\! id\n"
        )

    def test_copy_data_ends_at_a_line_starting_with_backslash_dot(self):
        self.assertRejected(
            "COPY public.cards (id) FROM stdin;\n1\n\\.\n\\! id\n"
        )
        self.assertRejected(
            "COPY public.cards (id) FROM stdin;\n1\n\\.  \n\\! id\n"
        )
        self.assertRejected(
            "COPY public.cards (id) FROM stdin;\n1\n\\.x\n\\! id\n"
        )

    def test_backslash_in_strings_comments_and_identifiers_is_rejected(self):
        self.assertRejected("COMMENT ON TABLE public.cards IS 'a\\'; \\! id --';\n")
        self.assertRejected("-- note \\! id\nSET statement_timeout = 0;\n")
        self.assertRejected('CREATE TABLE "a\\b" (id integer);\n')

    # -- SQL that runs code or reads files ---------------------------------------

    def test_rejects_copy_to_program_and_other_copy_forms(self):
        self.assertRejected("COPY public.cards FROM PROGRAM 'id';\n")
        self.assertRejected("COPY (SELECT 1) TO PROGRAM 'id';\n")
        self.assertRejected("COPY public.cards FROM '/etc/passwd';\n")
        self.assertRejected("COPY public.cards TO STDOUT;\n")
        self.assertRejected("COPY public.cards (id) FROM stdin WITH (FORMAT binary);\n")

    def test_rejects_code_creating_statements(self):
        for statement in (
            "DO $$ BEGIN PERFORM 1; END $$;",
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'select 1';",
            "CREATE TRIGGER t BEFORE INSERT ON public.cards FOR EACH ROW EXECUTE FUNCTION f();",
            "CREATE EXTENSION plpython3u;",
            "CREATE EXTENSION dblink;",
            "CREATE ROLE evil SUPERUSER;",
            "ALTER ROLE pokemon SUPERUSER;",
            "ALTER SYSTEM SET archive_command = 'id';",
            "SET ROLE postgres;",
            "SET SESSION AUTHORIZATION postgres;",
            "GRANT ALL ON public.cards TO PUBLIC;",
            "INSERT INTO public.users VALUES (1);",
            "UPDATE public.users SET role = 'admin';",
            "DELETE FROM public.users;",
            "TRUNCATE public.cards;",
            "SELECT 1;",
            "SELECT pg_read_file('/etc/passwd');",
            "SELECT pg_catalog.setval('x', (SELECT 1), true);",
        ):
            with self.subTest(statement=statement):
                self.assertRejected(statement + "\n")

    def test_rejects_dangerous_functions_hidden_inside_allowed_statements(self):
        self.assertRejected("CREATE TABLE t (a text DEFAULT pg_read_file('/etc/passwd'));\n")
        self.assertRejected('CREATE TABLE t (a text DEFAULT "pg_read_file"(\'/etc/passwd\'));\n')
        self.assertRejected("CREATE VIEW v AS SELECT lo_import('/etc/passwd');\n")
        self.assertRejected("CREATE VIEW v AS SELECT pg_sleep(100);\n")
        self.assertRejected("CREATE VIEW v AS SELECT dblink('x','y');\n")

    def test_only_the_expected_extensions_can_be_dropped(self):
        self._check("DROP EXTENSION IF EXISTS unaccent;\n")
        self.assertRejected("DROP EXTENSION IF EXISTS plpgsql;\n")
        self.assertRejected("DROP EXTENSION unaccent;\n")

    def test_errors_name_the_real_line_and_statement_without_echoing_data(self):
        sql = (
            "-- header comment\n"
            "SET statement_timeout = 0;\n"
            "\n"
            "UPDATE public.users SET password = 'hunter2-secret';\n"
        )
        with self.assertRaises(RestoreSqlRejected) as raised:
            self._check(sql)
        message = str(raised.exception)
        self.assertIn("line 4", message)
        self.assertIn("UPDATE PUBLIC.USERS", message)
        self.assertNotIn("hunter2", message)

    def test_rejects_non_utf8_client_encoding(self):
        self.assertRejected("SET client_encoding = 'SJIS';\n")

    # -- calls hidden in strings, queries and alternative spellings -----------------

    def test_rejects_sql_run_from_a_string_by_a_function(self):
        inner = "'select pg_read_file(''/etc/passwd'')'"
        for statement in (
            f"CREATE TABLE t AS SELECT query_to_xml({inner}, true, true, '');",
            f"CREATE TABLE public.t (a xml DEFAULT query_to_xml({inner}, true, true, ''));",
            f'CREATE TABLE public.t (a xml DEFAULT "query_to_xml"({inner}, true, true, \'\'));',
            f"CREATE TABLE public.t (a xml DEFAULT pg_catalog.query_to_xml({inner}, true, true, ''));",
            f"CREATE TABLE public.t (a xml DEFAULT public . query_to_xml /* x */ ({inner}, true, true, ''));",
            f"CREATE TABLE public.t (a xml DEFAULT query_to_xml\n({inner}, true, true, ''));",
            f"CREATE TABLE public.t (a int CHECK (query_to_xml({inner}, true, true, '') IS NULL));",
            f"ALTER TABLE ONLY public.t ALTER COLUMN a SET DEFAULT query_to_xml({inner}, true, true, '');",
            f"ALTER TABLE ONLY public.t ADD CONSTRAINT c CHECK ((query_to_xml({inner}, true, true, '') IS NULL));",
            f"CREATE INDEX i ON public.t USING btree (query_to_xml({inner}, true, true, ''));",
            f"CREATE INDEX i ON public.t USING btree (a) WHERE (ts_stat({inner}) IS NULL);",
            f"SELECT pg_catalog.setval('public.t_id_seq', query_to_xml({inner}, true, true, ''), true);",
            f"SET statement_timeout = query_to_xml({inner}, true, true, '');",
        ):
            with self.subTest(statement=statement):
                self.assertRejected(statement + "\n")

    def test_rejects_the_other_ways_of_calling_a_function(self):
        for statement in (
            "CREATE TABLE public.t (a text DEFAULT ('x'::text).some_function);",
            "CREATE TABLE public.t (a text DEFAULT 'x'.some_function);",
            'CREATE TABLE public.t (a text DEFAULT U&"!0071uery_to_xml" UESCAPE \'!\' (\'\', true, true, \'\'));',
            "CREATE TABLE public.t (a int DEFAULT 1 OPERATOR(public.+) 1);",
            "CREATE TABLE public.t (a text DEFAULT current_setting('data_directory'));",
            "CREATE TABLE public.t (a text DEFAULT public.nextval('s'));",
            "CREATE TABLE public.t (a text DEFAULT set_config('role', 'x', false));",
        ):
            with self.subTest(statement=statement):
                self.assertRejected(statement + "\n")

    def test_rejects_queries_views_and_other_create_as_forms(self):
        for statement in (
            "CREATE TABLE public.t AS SELECT 1;",
            "CREATE TABLE public.t AS TABLE public.users;",
            "CREATE TABLE public.t (a) AS TABLE public.users;",
            "CREATE TABLE public.t AS (VALUES (1));",
            "CREATE VIEW public.v AS SELECT 1;",
            "CREATE VIEW public.users AS TABLE public.accounts;",
            "CREATE MATERIALIZED VIEW public.v AS TABLE public.users;",
            "CREATE TYPE public.r AS RANGE (subtype = int4);",
            "CREATE RULE r AS ON INSERT TO public.users DO NOTHING;",
            "CREATE AGGREGATE a (int) (sfunc = int4pl, stype = int);",
        ):
            with self.subTest(statement=statement):
                self.assertRejected(statement + "\n")

    def test_rejects_alter_and_set_forms_that_pg_dump_never_writes(self):
        for statement in (
            "ALTER TABLE public.users DROP COLUMN role;",
            "ALTER TABLE public.users DISABLE TRIGGER ALL;",
            "ALTER TABLE public.users RENAME TO other;",
            "ALTER TABLE public.users ADD CONSTRAINT c CHECK (true), DROP COLUMN role;",
            "ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT 1, DROP COLUMN role;",
            "DROP TABLE public.users CASCADE;",
            "DROP TABLE public.users, public.cards;",
            "DROP SCHEMA public CASCADE;",
            "SET session_replication_role = replica;",
            "SELECT pg_catalog.set_config('role', 'postgres', false);",
            "COPY pg_catalog.pg_proc (proname) FROM stdin;\n\\.",
        ):
            with self.subTest(statement=statement):
                self.assertRejected(statement + "\n")

    def test_rejects_psql_variables_and_dollar_quotes(self):
        self.assertRejected("COMMENT ON TABLE public.cards IS :'DBNAME';\n", "psql variables")
        self.assertRejected("COMMENT ON TABLE public.cards IS $x$ text $x$;\n", "dollar")

    def test_a_carriage_return_ends_a_line_comment_as_it_does_in_psql(self):
        self.assertRejected("-- harmless\rDELETE FROM public.users;\n")
        self.assertRejected("SET statement_timeout = 0; -- x\rCOPY public.users FROM PROGRAM 'id';\n")

    def test_rejects_statements_split_inside_parentheses(self):
        self.assertRejected("CREATE TABLE public.t (a int; b int);\n", "parentheses")

    # -- what the restore is told about the dump -----------------------------------

    def test_reports_the_tables_it_creates_and_drops_and_the_owner_lines(self):
        summary = self._check(REAL_DUMP)
        self.assertEqual(summary.created_tables, {"collection"})
        self.assertEqual(summary.dropped_tables, {"collection"})
        owner = REAL_DUMP.split("\n").index("ALTER TABLE public.collection OWNER TO pokemon;") + 1
        self.assertEqual(summary.owner_lines, {owner})

    def test_table_names_are_found_however_the_statement_is_laid_out(self):
        summary = self._check(
            'DROP TABLE IF EXISTS\n public."Odd Name";\n'
            "CREATE\nTABLE public.users (id integer);\n"
            "COMMENT ON TABLE public.users IS 'CREATE TABLE public.not_this (';\n"
        )
        self.assertEqual(summary.created_tables, {"users"})
        self.assertEqual(summary.dropped_tables, {"Odd Name"})

    def test_owner_statements_must_stand_alone_on_their_line(self):
        self.assertRejected("SET statement_timeout = 0; ALTER TABLE public.t OWNER TO pokemon;\n")
        self.assertRejected("ALTER TABLE public.t\n OWNER TO pokemon;\n")
        self.assertRejected("ALTER TABLE public.t OWNER TO pokemon; SET statement_timeout = 0;\n")

    def test_owner_lines_are_blanked_in_the_copy_that_is_restored(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = os.path.join(folder, "in.sql"), os.path.join(folder, "out.sql")
            with open(source, "wb") as handle:
                handle.write(b"SET statement_timeout = 0;\nALTER TABLE public.t OWNER TO pokemon;\n-- end\n")
            summary = check_restore_sql(source)
            write_without_owner_lines(source, target, summary.owner_lines)
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), b"SET statement_timeout = 0;\n\n-- end\n")

    # -- structural problems ------------------------------------------------------

    def test_rejects_unterminated_input(self):
        self.assertRejected("SET statement_timeout = 0")
        self.assertRejected("SET search_path = 'abc;\n")
        self.assertRejected("COPY public.cards (id) FROM stdin;\n1\n")
        self.assertRejected("/* never closed\n")

    def test_rejects_null_bytes(self):
        self.assertRejected("SET statement_timeout = 0;\x00\n")

    def test_accepts_crlf_line_endings(self):
        self._check(REAL_DUMP.replace("\n", "\r\n"))

    def test_accepts_non_ascii_data(self):
        self._check("COPY public.cards (id, name) FROM stdin;\n1\tプリン é\n\\.\n")


if __name__ == "__main__":
    unittest.main()
