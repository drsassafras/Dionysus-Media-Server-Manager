+++
type = "internal"
summary = "Tests for the IPv6 home networks, passkey proof given ahead and Syncthing's restart"
+++

Tests now reach App.lan6_networks and TrueNASClient.networks, the server's own-IPv6 check (_own6), passkey/prove and Auth.prove, unknown passkey and authenticator steps (404), and Syncthing.restart_app. The prefetch test for movies in a collection no longer spends a fixed 5 s pause of its 10 s: the pause's re-check interval is reader.PAUSE_POLL, made short in that test.
