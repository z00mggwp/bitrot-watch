> **Note:** This project is no longer actively developed. The code and releases stay available.

# bitrot-watch

[![CI](https://github.com/z00mggwp/bitrot-watch/actions/workflows/ci.yml/badge.svg)](https://github.com/z00mggwp/bitrot-watch/actions/workflows/ci.yml)

**Your backup may be copying broken photos. Find out while you still have a good copy.**

Disks and USB sticks sometimes change a few bits without any error. The file keeps its name, size and date, so backup tools see nothing and may replace the good copy with the bad one. bitrot-watch remembers what every file contained and tells you when that changes on its own.

```sh
pip install git+https://github.com/z00mggwp/bitrot-watch

bitrot-watch start   /mnt/photos                # once: record every file
bitrot-watch check   /mnt/photos                # now and then: read everything and compare
bitrot-watch update  /mnt/photos                # accept your own edits and new files
bitrot-watch compare /mnt/photos /mnt/backup    # is the second copy still good?
```

```
18231 files are unchanged

DAMAGED: the content changed but the date did not (1)
  2016/08/IMG_2231.jpg

Edited (2)
  notes.txt
  budget.ods
```

For scripts, use `bitrot-watch check /mnt/photos --json` or
`bitrot-watch update /mnt/photos --json`. Standard output contains one object:
`ok` counts unchanged files; `damaged`, `changed`, `missing`, `new`, and
`unreadable` list names relative to the folder; and `moved` lists pairs of
`[old_name, new_name]`. JSON includes every finding regardless of `--limit`.
The commands keep their usual exit codes. Errors without a report go to stderr.

- Tells **damage** apart from normal edits, moved files and new files
- `update` never accepts damage: a damaged file stays on the list until you restore it
- The record is one file, `.bitrot-watch.json`, inside the folder. It travels with the disk and checks itself for damage
- Exit code 1 when something is wrong, so it works in cron or Task Scheduler
- Never changes your files

It finds damage; it cannot repair it. Keep a second copy to restore from. Damage that happened before `start` cannot be seen.

Python 3.10+, no dependencies.

## License

MIT
