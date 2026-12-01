// The only component of the scene. It starts the test runner when a job file was given, otherwise the demo.
// A job file is given on the command line (desktop):  <game> --alphaclip-jobs <jobs.json>
// or by putting it at  <writable path>/alphaclip-test/jobs.json  (devices; the test deletes it afterwards).
// <game> --alphaclip-shot <file.rgba>  runs the demo for a moment, writes what is on screen as raw RGBA and quits.
import { _decorator, Component, error, native } from 'cc';
import { NATIVE } from 'cc/env';
import { runDemo } from './Demo';
import { runTests } from './TestRunner';

const { ccclass } = _decorator;

function argument (name: string): string {
    if (!NATIVE) { return ''; }
    const argv = (native.process && native.process.argv) || [];
    const at = argv.indexOf(name);
    return at >= 0 && at + 1 < argv.length ? argv[at + 1] : '';
}

function findJobs (): string {
    if (!NATIVE) { return ''; }
    const given = argument('--alphaclip-jobs');
    if (given) { return given; }
    const fixed = `${native.fileUtils.getWritablePath()}alphaclip-test/jobs.json`;
    return native.fileUtils.isFileExist(fixed) ? fixed : '';
}

@ccclass('Boot')
export class Boot extends Component {
    start (): void {
        const jobs = findJobs();
        const run = jobs ? runTests(this.node, jobs) : runDemo(this.node, argument('--alphaclip-shot'));
        run.catch((e: Error) => error(`AlphaClip: ${e.message}`));
    }
}
