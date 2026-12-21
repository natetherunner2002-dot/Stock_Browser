// Builds the single-file pages from web/template.html + src/events.js + src/status.js:
//   web/index.html            (shareable page: demo and replay)
//   server/public/index.html  (served by the live server)
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');
const events = fs.readFileSync(path.join(root, 'src', 'events.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, 'template.html'), 'utf8').replace('/*EVENTS_JS*/', () => events)
  .replace('/*STATUS_JS*/', () => fs.readFileSync(path.join(root, 'src', 'status.js'), 'utf8'));
fs.writeFileSync(path.join(__dirname, 'index.html'), html);
fs.writeFileSync(path.join(root, 'server', 'public', 'index.html'), html);
fs.copyFileSync(path.join(root, 'src', 'events.js'), path.join(root, 'server', 'events.js'));
console.log('built web/index.html and server/public/index.html');
