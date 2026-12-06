#!/bin/sh
# One command: tests, then the award memo on both packages. Needs only Python 3.9+. No network, no model.
set -e
python3 -W ignore -m unittest discover -s tests
python3 -m tradeline.demo data/switchgear
echo
python3 -m tradeline.demo data/chillers
