+++
type = "security"
summary = "Requests the app doesn't expect are refused, and a device asking too fast is slowed"
+++

Every request to the app, its setup page and the optimizer is now held to the list of what each address takes: a field it doesn't know, a field sent twice, or a value of the wrong kind is refused before the app reads it (until now this was only logged). One device asking the same address more than 600 times at once, or more than 60 times a second after that, is answered "too many requests" until it slows down. Behind a reverse proxy, every device that comes through it counts as one.

The sign-in and account steps' list was brought up to date with what the page sends (any one proof for a new password or the authenticator's setup, the authenticator's code alone to finish it, and a passkey's proof before adding one).
