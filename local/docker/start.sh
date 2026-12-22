#!/bin/sh
# Same steps as the image's /usr/local/bin/app.sh, then start the server, except that config.js
# is written by render-config.js (Node) instead of confd, which crashes under Apple's Rosetta.
set -e
node /local/render-config.js
sed -i "s/CONFIG_VERSION/`date '+%s'`/" /usr/src/web/index.html
sed -i "s/Redirected path should match configured path/Redirected path ' +  Url.parse(options.redirectUri).pathname + 'should match configured path/" /usr/src/web/node_modules/client-oauth2/src/client-oauth2.js
exec node /usr/src/app/dist
