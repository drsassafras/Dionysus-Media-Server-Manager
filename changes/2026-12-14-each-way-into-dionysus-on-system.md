+++
type = "change"
summary = "Each way into Dionysus on System → Access has its own Disable and Delete"
+++

The Password, Recovery Key, Authenticator and Passkeys boxes each have a Disable and Delete button that deletes only that box's data. It's offered whenever something is kept, even when that box can't sign in. "Change Password" is now just "Password". Deleting the password still turns the sign-in off, but the recovery key, authenticator and passkeys are now kept (doing nothing) until you set a password again or delete them with their own button.

When a step asks you to confirm it's you, it now offers every way you have: your password, an authenticator code, your recovery key (in its own field) and a passkey. If you have passkeys that can't be used on this address, it says so.
