Place the HTTPS certificate for the public hostname here:

    fullchain.pem   certificate chain
    privkey.pem     private key (mode 600)

Both files are git-ignored. An internal CA certificate is fine as long
as every operator's browser trusts that CA.

The oauth2-proxy image runs as user and group id 65532 (it has since
v7.3.0). A key with mode 600 owned by anyone else is unreadable to it
and the container exits at startup with a TLS error. Make the files
readable by that id:

    # rootless Podman (maps 65532 inside the container to a subordinate id)
    podman unshare chown 65532:65532 tls/privkey.pem tls/fullchain.pem

    # rootful Podman or Docker
    sudo chown 65532:65532 tls/privkey.pem tls/fullchain.pem

Keep the private key at mode 600 (or 640) after changing the owner.
