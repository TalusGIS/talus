-- V130 — a removed person's username can be given out again.
--
-- A person who has made or changed anything keeps a row in platform.users after they are removed
-- (V091), so that history goes on naming them. Their sign-in account is deleted and the name is free
-- there, but the old rule here (V002: every username once, whoever has it) still counted the kept row,
-- so adding the same person again failed after their new sign-in account had been made.
--
-- The rule is now what it was meant to be: no two people who are on the roster share a username. A
-- removed row keeps its name and stands outside the rule. The api never looks a person up by username alone.
--
-- No row is changed. Every set of usernames that satisfied the old rule satisfies this one.

CREATE UNIQUE INDEX users_username_live_key ON platform.users (username) WHERE removed_at IS NULL;

ALTER TABLE platform.users DROP CONSTRAINT users_username_key;
