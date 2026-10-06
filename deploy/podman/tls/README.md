Place the HTTPS certificate for the public hostname here:

    fullchain.pem   certificate chain
    privkey.pem     private key (mode 600)

Both files are git-ignored. An internal CA certificate is fine as long
as every operator's browser trusts that CA.

The oauth2-proxy image runs as user id 2000. Under rootless Podman a
key with mode 600 owned by your host user is not readable by that id;
fix it with:

    podman unshare chown 2000:2000 tls/privkey.pem tls/fullchain.pem
