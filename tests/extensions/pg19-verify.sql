DO $verify$
BEGIN
    IF similarity('postgamma','postgamma') IS DISTINCT FROM 1::real
        OR ('k=>v'::hstore -> 'k') IS DISTINCT FROM 'v' THEN
        RAISE EXCEPTION 'trigram or hstore lookup failed';
    END IF;
    BEGIN
        INSERT INTO reservations VALUES ('east', '[2,4)');
        RAISE EXCEPTION 'overlapping reservation accepted';
    EXCEPTION WHEN exclusion_violation THEN
        NULL;
    END;
    BEGIN
        INSERT INTO mailboxes VALUES ('aLiCe');
        RAISE EXCEPTION 'case-insensitive duplicate accepted';
    EXCEPTION WHEN unique_violation THEN
        NULL;
    END;
    IF NOT EXISTS (SELECT FROM mailboxes WHERE address = 'ALICE') THEN
        RAISE EXCEPTION 'citext lookup failed';
    END IF;
    IF unaccent(U&'H\00F4tel') IS DISTINCT FROM 'Hotel' THEN
        RAISE EXCEPTION 'unaccent dictionary mismatch';
    END IF;
    IF (SELECT message FROM pgmq.read('extension_jobs', 0, 1))
        IS DISTINCT FROM '{"id":42}'::jsonb THEN
        RAISE EXCEPTION 'queue payload mismatch';
    END IF;
END
$verify$;
