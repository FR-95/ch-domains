#!/usr/bin/env node
// Backwards-compatible entry point. The analyzer always uses complete Git history.
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
execFileSync('python3',[fileURLToPath(new URL('./build-observatory.py',import.meta.url))],{stdio:'inherit'});
