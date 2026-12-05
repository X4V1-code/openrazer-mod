// Bridge the user's private Matter socket to the Qt event loop.
const path = require('node:path');
const os = require('node:os');
const readline = require('node:readline');
const WebSocket = require(path.join(os.homedir(), '.local/share/polychromatic-matter/node_modules/ws'));
const socketPath = path.join(process.env.XDG_RUNTIME_DIR, 'polychromatic-matter/controller.sock');
const ws = new WebSocket('ws+unix://' + socketPath + ':/ws');
ws.on('error', () => process.exit(1));
ws.on('close', () => process.exit(0));
ws.on('open', () => {
    const input = readline.createInterface({input: process.stdin});
    input.on('line', line => ws.send(line));
    input.on('close', () => ws.close());
});
ws.on('message', msg => process.stdout.write(msg.toString() + '\n'));
