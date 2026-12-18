#!/bin/sh
u="$1"; f="mc/$(echo "$u" | sed 's#https://money.com/##; s#/#_#g').html"
[ -s "$f" ] || curl -s -m 40 -A "Mozilla/5.0 (research; benchmark data build)" -o "$f" "$u"
