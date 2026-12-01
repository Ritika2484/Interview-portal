\set ON_ERROR_STOP on
\getenv app_password POSTGRES_APP_PASSWORD
\getenv migrate_password POSTGRES_MIGRATE_PASSWORD

CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE interview_app LOGIN PASSWORD :'app_password';
CREATE ROLE interview_migrate LOGIN PASSWORD :'migrate_password';
CREATE ROLE interview_backup LOGIN;
GRANT pg_read_all_data TO interview_backup;

REVOKE CONNECT, TEMP ON DATABASE interview FROM PUBLIC;
GRANT CONNECT ON DATABASE interview TO interview_app, interview_migrate, interview_backup;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO interview_app;
GRANT USAGE, CREATE ON SCHEMA public TO interview_migrate;
ALTER DEFAULT PRIVILEGES FOR ROLE interview_migrate IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO interview_app;
ALTER DEFAULT PRIVILEGES FOR ROLE interview_migrate IN SCHEMA public
    GRANT SELECT, USAGE ON SEQUENCES TO interview_app;

