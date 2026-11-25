# The operator runbook (production-change step 8)

Reader: the engineer in the window; it decides how to execute. Approvers read it too, to see what each step does.
Completeness wins; no word budget. File: `<slug>-runbook.md` beside the record. In this order:

1. **Header**: the change summary, the window, a link back to the record.
2. **Stage table**: one row per stage, hop or node; call out per-stage variation (a different flag, an extra config
   edit, a stage with no vendor documentation).
3. **Pre-window preparation**: everything doable before the window opens, including any baseline the verification
   will compare against.
4. **Numbered steps**: exact commands, the operator role per step (`[admin]`, `[db]`, `[platform engineer]`: a
   role, never a person), and the stop condition that ends the window.
5. **Verification**: full tables (test, expected result, who runs it); per-stage smoke tests apart from the final
   and business validation.
6. **Backout**: full numbered revert steps, then the post-backout verification.
7. **Reference detail**: vendor ticket tables, release-note extracts, file inventories: the source behind the
   record's Description and Justification.

Cite a procedure doc for any step that already exists in one (its id or path and section); write out in full any step
that exists nowhere else. Another team's system: its steps come from the user (that team's doc: an upload, or a file in the repo).

## A step that runs a script

A script runs only in a numbered step, and that step carries a `**What it does.**` block under its command, written
for an approver who never opens the script:

- where it runs and as whom (host, user, sudo or root);
- what it reads; what it changes (files, packages, services, configs, VMs), in order;
- its guards and stop conditions: what makes it refuse or stop, and the state it leaves then;
- the one typed confirmation, if any;
- what it never does (no reboot, no package list refresh, no secret printed);
- where its output and logs go.

    2. [admin] Flash the image on node 1.

           sudo bash /opt/fw/flash.sh --image 4.2.1

       **What it does.** Runs on node 1 as root. Reads the image and its checksum; writes the boot partition, then
       reboots node 1 once. Stops before writing when the checksum differs, leaving the old image active. No typed
       confirmation. Never touches node 2 and prints no secret. Logs to /var/log/fw-flash.log.

The gate (step 9, run on `<slug>-runbook.md`) fails a numbered step that runs a script with no such block.
