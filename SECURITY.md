# Security and safety

Treat the printer host, authorized print account, Moonraker, installed macros, selected print files and release source as trusted inputs. Anyone who controls that account or can change its settings can affect the printer. The mode flag limits normal use. It is not an access-control boundary against a hostile host.

The service uses a local HTTP client, a restricted serial instruction set and a non-root systemd unit. It opens no remote control listener. Touch requests are checked against current state. A timed-out command may already have run. Check the machine independently before retrying.

Keep an independent stop available. The on-screen stop needs confirmation, a working link and enabled controls. It cannot guarantee physical power isolation. A stopped or removed panel service does not stop a job or turn off heaters.

Keep keys, connection files, logs, camera images, printer configuration, model previews and user files private. Never paste unredacted tracebacks or real print data into an issue. If credentials are exposed, restrict access, rotate them and investigate their use before resuming publication.

For security issues, use **Security → Advisories → Report a vulnerability** on GitHub when available. If the button is missing, request a private contact route without posting technical details. Report safety problems with a minimal synthetic reproduction and the affected version. Do not test a fault on an operating printer.
