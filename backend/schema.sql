BEGIN IMMEDIATE;
CREATE TABLE assets(
    digest TEXT PRIMARY KEY NOT NULL CHECK(length(digest)=64 AND digest NOT GLOB '*[^0-9a-f]*'),
    bytes INTEGER NOT NULL, format TEXT NOT NULL, sample_rate INTEGER NOT NULL,
    channels INTEGER NOT NULL, frames INTEGER NOT NULL
);
CREATE TABLE projects(
    id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    updated_at INTEGER NOT NULL, archived_at INTEGER
);
CREATE TABLE tracks(
    id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES projects,
    digest TEXT NOT NULL REFERENCES assets, name TEXT NOT NULL, position INTEGER NOT NULL,
    gain_db REAL NOT NULL CHECK(gain_db BETWEEN -60 AND 6),
    pan REAL NOT NULL CHECK(pan BETWEEN -1 AND 1),
    mute INTEGER NOT NULL CHECK(mute IN (0,1)), solo INTEGER NOT NULL CHECK(solo IN (0,1)),
    removed_at INTEGER, UNIQUE(project_id,position), UNIQUE(project_id,id)
);
CREATE TABLE operations(
    id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES projects,
    kind TEXT NOT NULL, model TEXT, model_version TEXT, settings TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL, UNIQUE(project_id,id)
);
CREATE TABLE operation_tracks(
    project_id TEXT NOT NULL, operation_id TEXT NOT NULL, track_id TEXT NOT NULL,
    direction TEXT NOT NULL CHECK(direction IN ('in','out')), ordinal INTEGER NOT NULL, role TEXT,
    PRIMARY KEY(operation_id,direction,ordinal),
    FOREIGN KEY(project_id,operation_id) REFERENCES operations(project_id,id),
    FOREIGN KEY(project_id,track_id) REFERENCES tracks(project_id,id)
);
CREATE UNIQUE INDEX producer ON operation_tracks(track_id) WHERE direction='out';
PRAGMA user_version=1;
COMMIT;
