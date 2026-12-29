# Online portfolio

Lets the owner see the collection from any device after signing in, and show a
guest version through a link that can be turned off. Off until it is set up.

1. Create a new project at supabase.com (the free plan is enough).
2. SQL Editor: paste `portfolio.sql` and run it.
3. Authentication, Users: add one user with your email and a strong password.
4. Authentication, sign-in settings: turn off new user sign-ups.
5. Put the project URL and the **publishable** key in `brickonomy/config.json`
   as `supabase_url` and `supabase_key`. Never the secret key: it is refused.
6. Run `run.bat`, open Portfolio, and sign in under "Online portfolio".
7. Rebuild and publish the site once, so its portfolio page has the sign-in.

Guests never receive what was paid, purchase dates, notes or the wishlist; the
computer that uploads leaves them out. "Stop showing" deletes the link.
