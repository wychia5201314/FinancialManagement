#!/bin/sh
# Prints a new random key for ENCRYPTION_KEY (urlsafe base64 of 32 random bytes = a Fernet key).
# Keep it with your backups' password: without it, two-factor secrets cannot be decrypted
# (you would then reset two-factor with `python -m app.cli reset-2fa`).
head -c 32 /dev/urandom | base64 | tr '+/' '-_'
