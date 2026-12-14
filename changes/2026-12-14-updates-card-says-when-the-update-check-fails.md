+++
type = "fix"
summary = "Updates says when the update check fails, and only offers builds whose image was published"
+++

The Updates card used to keep saying "Up to date" with the time of the last check that worked when later checks failed; it now shows the error and when the last good check was. The newest build is now read from the image workflow alone, so a push whose image failed to build isn't offered. A paired Dionysus running a newer version is no longer said to be asked to update; the card says this side is the one to update, and nothing is asked over the link while this side's own check is failing.

Installs from before the rename to Dionysus (0.16.22 and earlier) look for their version file under its old name and can't see newer builds: update those once from TrueNAS (pull the image and restart the app).
