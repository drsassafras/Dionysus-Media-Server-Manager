+++
type = "fix"
summary = "Merge Duplicates no longer joins different films that Plex matched to one entry"
+++

Merge Duplicates now decides which files are the same film, and which are the very same file, with the same code as Dissimilar file naming, Split Apart and The same file on different items. A record that Plex matched to the wrong film (Suor Angelica matched as Gianni Schicchi, Romeo and Juliet as The Winter's Tale) is no longer offered for a merge that Split Apart would only take apart again. Two copies of one file are still merged, and a copy is now also checked by its bytes at both ends.
