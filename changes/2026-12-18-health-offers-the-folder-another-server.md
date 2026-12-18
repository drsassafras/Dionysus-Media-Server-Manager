+++
type = "fix"
summary = "Health maps a second server's own path to a shared folder in one click, and renames stick"
+++

A library on another media server (Audiobookshelf's /audiobooks over Plex's /data/Audiobooks, say) whose folder this app mounts under another path now has a Use button on Health that maps it to the folder its files were found in. Until it's found, no record-size advice is given for it. A server renamed while the libraries were being read (just after a restart) now gets its new name: the scan asked for then runs once the one under way is done, instead of being dropped.
