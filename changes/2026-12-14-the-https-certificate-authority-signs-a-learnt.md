+++
type = "security"
summary = "The HTTPS certificate authority signs a name your router gives only by that exact name"
+++

When your router names the NAS (truenas.starlit, say), Dionysus's own certificate authority now signs that exact name, not every name on that domain. Only a domain the container is set up with is signed whole. A router answer with a public name can no longer widen what the authority may sign.
