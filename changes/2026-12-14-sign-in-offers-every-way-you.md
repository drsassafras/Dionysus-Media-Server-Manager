+++
type = "feature"
summary = "Each way in signs in on its own, and every sign-in step offers all the ways you have"
+++

Your password, the authenticator, passkeys and the recovery key now each sign you in on their own: none of them needs a password. Deleting the password keeps the others working; the sign-in turns off only when the last way in is deleted.

The sign-in page shows every way that's set up and works where you opened it, all at once (a field for your password or recovery key, the authenticator code's field with an OR between them, and the passkey button). Your password and recovery key share one field, "Password or recovery key", that takes either. "Can’t sign in?", at the foot of the form, says what each way does and, if none of them works, how to set a temporary password in TrueNAS. When none can be used there, it shows no form: it says so and how to get back in. Passkeys that can't be used at this address are said.

On System → Access, each way has its own set-up or change button (Set Password or Change Password, Make a Recovery Key, Set Up Authenticator or Set Up Again, Add a Passkey) and its own Disable and Delete. Every one of them opens the same "confirm it's you" step, which offers every way you have at once; the Password box no longer asks for "Your password" first. With nothing set up, nothing is asked. Set Up Again moves the authenticator to a new phone, and the old one keeps working until the new one's code is typed.
