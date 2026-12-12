DO $create$
BEGIN
    CREATE EXTENSION pg_trgm;
    CREATE EXTENSION hstore;
    CREATE EXTENSION btree_gist;
    CREATE EXTENSION citext;
    CREATE EXTENSION unaccent;
    CREATE EXTENSION pgmq;
    CREATE TABLE reservations (
        room text,
        slot int4range,
        EXCLUDE USING gist (room WITH =, slot WITH &&)
    );
    INSERT INTO reservations VALUES ('east', '[1,5)'), ('west', '[1,5)');
    CREATE TABLE mailboxes (address citext UNIQUE);
    INSERT INTO mailboxes VALUES ('Alice');
    PERFORM pgmq.create('extension_jobs');
    PERFORM pgmq.send('extension_jobs', '{"id":42}'::jsonb);
END
$create$;
