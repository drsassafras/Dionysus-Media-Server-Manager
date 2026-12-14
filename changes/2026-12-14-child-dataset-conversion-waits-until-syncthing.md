+++
type = "fix"
summary = "Converting a folder to a child dataset waits until Syncthing can see it before resuming it"
+++

A folder synced by Syncthing could lose its files on the other site: Syncthing's container, started before the new dataset took the folder's place, saw an empty folder once resumed and sent every file to the other site as deleted, and the old copy was then deleted too.

Verify now checks that Syncthing sees the dataset before the folder sync is resumed: Syncthing started since (its API), or its volume passing new datasets on (rslave, from its app in TrueNAS). Until then it offers Restart Syncthing Now, through TrueNAS, with the folder kept paused, or I've Restarted Syncthing where it can't be seen from here. Once resumed, the old copy isn't deleted until Syncthing has scanned the folder and has a sample of the dataset's files on record, none of them as deleted; without Syncthing's API, you say so after looking at its Recent Changes. A folder sync seen recording the files as deleted is an error, with Pause the Folder in Syncthing.

The conversion now takes a snapshot of the dataset that holds the folder, through TrueNAS, before the copy starts, and another just before the old copy is deleted, whatever the Backup preference; if TrueNAS doesn't take it, nothing is done. They're kept for the backup days like the app's other snapshots.

Create and Verify also warn when no periodic snapshot task in TrueNAS covers the new dataset, such as a task on the parent that isn't recursive.
