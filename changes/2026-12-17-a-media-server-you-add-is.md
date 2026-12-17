+++
type = "feature"
summary = "A media server you add is looked for on TrueNAS and its usual ports, and its card opens"
+++

Audiobookshelf, Jellyfin and Emby are looked for the way Plex is: at the address TrueNAS gives its app for that server, then at the server's usual ports on the TrueNAS and Plex hosts. The first that answers fills in the server address. A server that answers only over plain http on another machine isn't filled in, since its key is never sent over plain http across the network, and its card says where it answered.

Audiobookshelf has no https of its own, so its card now offers "Send the key over plain http" for an http:// address on your home network. It's off until you turn it on, it goes off again if the server moves to another host, and no other kind of server has it. An Audiobookshelf found on your home network over plain http is filled in, and its key waits for that switch.

When Dionysus runs as an app on the same TrueNAS (it finds its own container among TrueNAS's apps), the NAS's own addresses count as this machine: a server there is reached over plain http with its key, since that traffic goes from container to host and never onto the network, and the search tries those addresses first. Its card says the key never leaves the NAS.

Every service's addresses are now tried nearest first: this machine, then your home network (private addresses, Tailscale, .local names), then the internet. Plex, Syncthing and the MQTT login also count the NAS's own addresses as this machine when Dionysus runs on it, so a plain http connection there is allowed. TrueNAS itself still needs https, since it revokes keys sent over plain http.

Audiobookshelf's card now says where to make its API key: Settings, then API Keys, with no expiry and acting for an admin.
