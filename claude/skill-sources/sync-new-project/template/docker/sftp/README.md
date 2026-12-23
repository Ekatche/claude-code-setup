# Local SFTP server

Image: `lscr.io/linuxserver/openssh-server`, pinned in `../compose.dev.yaml`. For local runs only.

Chosen because it is maintained (rebuilt regularly by LinuxServer.io) and accepts a public key
(`PUBLIC_KEY`) as well as a password (`PASSWORD_ACCESS`, `USER_PASSWORD`). Its authors discourage
passwords on a server exposed to the internet; this one is published on `127.0.0.1` only.

Documentation: <https://github.com/linuxserver/docker-openssh-server>

At start-up `init.sh` creates `incoming/`, `processed/` and `failed/` in the login directory,
copies `incoming/*.csv` of this folder into `incoming/`, and writes the public host keys to a
volume the scheduler reads as its `known_hosts`. Host keys are verified, never accepted blindly.
