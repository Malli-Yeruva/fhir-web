// Writes /usr/src/web/config.js (the React app's runtime settings) from the image's confd template,
// the way confd's env backend does: {{ getv "/react/app/foo/bar" "default" }} becomes
// $REACT_APP_FOO_BAR, or the default when that variable is not set.
// Used instead of confd, whose Intel build crashes under Apple's Rosetta ("bss_size overflow").
const fs = require('fs');

const TEMPLATE = '/etc/confd/templates/config.js.tmpl';
const OUT = '/usr/src/web/config.js';

const template = fs.readFileSync(TEMPLATE, 'utf8');
const rendered = template.replace(
  /\{\{\s*getv\s+"\/?([a-z0-9/_]+)"(?:\s+"([^"]*)")?\s*\}\}/g,
  (_, key, fallback) => {
    const name = key.replace(/\//g, '_').toUpperCase();
    return process.env[name] !== undefined ? process.env[name] : fallback ?? '';
  }
);
if (rendered.includes('{{')) {
  console.error(`${OUT}: template parts left that this script does not understand`);
  process.exit(1);
}

// The template lacks some settings the app reads (e.g. REACT_APP_ENABLE_USERS, _USER_GROUPS,
// _USER_ROLES, _USER_SYNC), which then fall back to the build-time defaults in app/.env.sample.
// Pass every other REACT_APP_* variable of the container through as well.
const extra = Object.keys(process.env)
  .filter((name) => name.startsWith('REACT_APP_') && !rendered.includes(`${name}:`))
  .sort()
  .map((name) => `  ${name}: ${JSON.stringify(process.env[name])},`);
const end = rendered.lastIndexOf('}');
const output = extra.length ? `${rendered.slice(0, end)}${extra.join('\n')}\n${rendered.slice(end)}` : rendered;

fs.writeFileSync(OUT, output);
console.log(`${OUT} written from ${TEMPLATE}` + (extra.length ? ` + ${extra.length} extra settings` : ''));
