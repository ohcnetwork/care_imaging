-- Synthetic local integration only; app roles are not cluster administrators.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'care_imaging_app') THEN
    CREATE ROLE care_imaging_app LOGIN PASSWORD 'synthetic_a_only' CREATEDB NOSUPERUSER NOCREATEROLE NOINHERIT;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'care_imaging_b_app') THEN
    CREATE ROLE care_imaging_b_app LOGIN PASSWORD 'synthetic_b_only' CREATEDB NOSUPERUSER NOCREATEROLE NOINHERIT;
  END IF;
END $$;
ALTER DATABASE care_imaging OWNER TO care_imaging_app;
REVOKE CONNECT ON DATABASE care_imaging FROM PUBLIC;
GRANT CONNECT ON DATABASE care_imaging TO care_imaging_app;
SELECT 'CREATE DATABASE care_imaging_b OWNER care_imaging_b_app'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'care_imaging_b')\gexec
REVOKE CONNECT ON DATABASE care_imaging_b FROM PUBLIC;
GRANT CONNECT ON DATABASE care_imaging_b TO care_imaging_b_app;
