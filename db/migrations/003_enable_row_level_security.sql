-- Least-privilege roles and row level security.
--
-- glote_reader  reads both tables and nothing else (used by render.py).
-- glote_loader  reads both tables and adds observations (used by load_weather.py).
--
-- Every other role matches no policy and is denied by default. On Supabase
-- that includes the anon and authenticated roles behind the auto-generated
-- Data API, which can otherwise reach any table in the public schema.
-- The table owner (the role that runs migrations and seeds) is not subject
-- to these policies.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'glote_reader') THEN
        CREATE ROLE glote_reader NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'glote_loader') THEN
        CREATE ROLE glote_loader NOLOGIN;
    END IF;
END
$$;

-- Lets the connecting role step down with SET LOCAL ROLE.
GRANT glote_reader, glote_loader TO CURRENT_USER;

GRANT USAGE ON SCHEMA public TO glote_reader, glote_loader;
GRANT SELECT ON cities, weather_observations TO glote_reader, glote_loader;
GRANT INSERT ON weather_observations TO glote_loader;
GRANT USAGE ON SEQUENCE weather_observations_id_seq TO glote_loader;

ALTER TABLE cities               ENABLE ROW LEVEL SECURITY;
ALTER TABLE weather_observations ENABLE ROW LEVEL SECURITY;
-- No policies on purpose: only the owner reads or writes migration history.
ALTER TABLE schema_migrations    ENABLE ROW LEVEL SECURITY;

CREATE POLICY cities_read ON cities
    FOR SELECT TO glote_reader, glote_loader
    USING (true);

CREATE POLICY observations_read ON weather_observations
    FOR SELECT TO glote_reader, glote_loader
    USING (true);

CREATE POLICY observations_insert ON weather_observations
    FOR INSERT TO glote_loader
    WITH CHECK (true);
