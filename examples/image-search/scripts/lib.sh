#!/bin/sh
# Shared helpers for the simulated image-search stack. Run from project root.

svc_up() { mkdir -p state/services; : > "state/services/$1.up"; }
svc_down() { rm -f "state/services/$1.up"; }
