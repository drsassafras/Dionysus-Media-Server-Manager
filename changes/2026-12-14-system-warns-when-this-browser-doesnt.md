+++
type = "feature"
summary = "System warns when this browser doesn't trust Dionysus's certificate, and says how to fix it"
+++

The System page now says at the top when this browser doesn't trust Dionysus's certificate, pointing to the steps under Access → Trusted HTTPS. Those steps, and the sign-in page's "How to trust it", now:

- say to quit the browser completely and open it again once the certificate is trusted, since a browser left open can keep its old answer;
- include steps for Linux (the system's list, and Chrome, Brave and Edge's own);
- say when Dionysus has made a new certificate authority since this browser last trusted one, so the old one no longer matches.
