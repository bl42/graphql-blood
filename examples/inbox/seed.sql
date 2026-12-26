-- Run as the owner of an empty example database with a separate reader role.
CREATE TABLE inbox_messages (
    mailbox text NOT NULL,
    sequence integer NOT NULL CHECK (sequence > 0),
    subject text NOT NULL,
    sender_id text NOT NULL,
    PRIMARY KEY (mailbox, sequence)
);
CREATE TABLE inbox_senders (
    mailbox text NOT NULL,
    id text NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (mailbox, id)
);
INSERT INTO inbox_messages VALUES
    ('north', 3, 'Schedule posted', 'captain'),
    ('north', 2, 'New venue', 'retired'),
    ('north', 1, 'Welcome', 'captain'),
    ('south', 1, 'Final results', 'captain');
INSERT INTO inbox_senders VALUES
    ('north', 'captain', 'Ada'),
    ('south', 'captain', 'Lin'),
    ('south', 'retired', 'Private to south');
GRANT SELECT ON inbox_messages, inbox_senders TO reader;
