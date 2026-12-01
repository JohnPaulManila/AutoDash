CREATE ROLE autodash_app LOGIN PASSWORD 'autodash_app';
GRANT CONNECT ON DATABASE autodash TO autodash_app;
GRANT USAGE ON SCHEMA public TO autodash_app;
