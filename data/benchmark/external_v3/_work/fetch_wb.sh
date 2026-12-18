#!/bin/sh
u="$1"; ts="$2"; f="arch/$(echo "$u" | sed 's#.*moneymag_archive/##; s#/index.htm##; s#/#_#g').html"
[ -s "$f" ] || curl -s -m 60 -L -o "$f" "https://web.archive.org/web/${ts}id_/${u}"
