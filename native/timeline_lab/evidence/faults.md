# 暫代存檔格式的故障注入

Store under test: provisional stand-in (NOT the 2BYTES01 store)

| fault | experiments | endings | rules broken |
|---|---:|---|---:|
| a block is blank | 360 | an earlier state can be recovered 360; opened, with a notice 91; refused, with the reason 269 | 0 |
| a block is missing | 360 | an earlier state can be recovered 360; opened, with a notice 91; refused, with the reason 269 | 0 |
| a newer version saved meanwhile | 6 | the save is refused 12 | 0 |
| another program in the middle of a save | 98 | the other one is turned away 98 | 0 |
| another program saved meanwhile | 6 | the save is refused 12 | 0 |
| attachment altered | 12 | refused, with the reason 12 | 0 |
| attachment missing | 12 | refused, with its name 12 | 0 |
| disk full | 478 | opened 428; refused, nothing was saved yet 50 | 0 |
| file cut short | 360 | an earlier state can be recovered 360; opened, with a notice 205; refused, with the reason 155 | 0 |
| file from a newer version | 6 | refused, with the version 6 | 0 |
| file missing | 6 | refused, with the reason 6 | 0 |
| index damaged | 6 | an earlier state can be recovered 6; opened 6 | 0 |
| index from the future | 6 | an earlier state can be recovered 6; opened, with a notice 6 | 0 |
| index lost | 6 | an earlier state can be recovered 6; opened 6 | 0 |
| index out of date | 6 | an earlier state can be recovered 6; opened 6 | 0 |
| one failed operation | 478 | opened 416; refused, nothing was saved yet 62 | 0 |
| one wrong bit | 360 | an earlier state can be recovered 360; opened, with a notice 43; refused, with the reason 317 | 0 |
| power cut around a rename | 2088 | no file yet 288; opened 1800 | 0 |
| power cut before a sync | 1872 | no file yet 262; opened 1361; opened, with a notice 249 | 0 |
| power cut while writing | 1776 | no file yet 240; opened 1536 | 0 |
| two programs at once | 6 | the second is turned away 6 | 0 |
| whole commits cut off | 30 | an earlier state can be recovered 30; opened, with a notice 30 | 0 |

8338 experiments, 0 rules broken

## 故意放入的 14 種存檔錯誤

| defect of the store | broken rules found | first |
|---|---:|---|
| CommitIsNotSynced | 1192 | power cut around a rename: before operation 16 (create lab.2byteproj.index.new): commit Some(1) was reported as saved, the file ends at 0 |
| CheckpointIsNotSynced | 237 | power cut around a rename: before operation 10 (create lab.2byteproj.index.new): the project does not open any more: Damaged { what: "the head of the file is missing", last_good: None } |
| CheckpointWritesInPlace | 132 | power cut while writing: before operation 46 (write 1545 bytes to lab.2byteproj): the project does not open any more: Damaged { what: "the head of the file is missing", last_good: None } |
| NamesAreNotSynced | 988 | power cut around a rename: before operation 10 (create lab.2byteproj.index.new): the project does not open any more: NotFound |
| ChecksAreIgnored | 2 | one wrong bit: byte 8575 bit 3: commit 9 does not hold what was committed |
| DamagedOpensEmpty | 456 | file cut short: after 63 of 4388 bytes: commit 0 does not hold what was committed |
| DamagedBytesAreNotKept | 144 | file cut short: after 1683 of 4388 bytes: the next save wrote over the damaged file, and no copy is left |
| NewerFormatIsRewritten | 12 | file from a newer version: the old program opened it for writing |
| NoLock | 38 | another program in the middle of a save: before step 0 of a commit: this program was told Ok(()), the other Some(Ok(2)), and the file ends at commit 2 |
| ForeignChangeIsOverwritten | 24 | another program saved meanwhile: commit overwrote what the other program had saved |
| IndexIsBelieved | 126 | file cut short: after 2296 of 4388 bytes: commit 9 does not hold what was committed |
| MissingAttachmentIsSilent | 24 | attachment missing: lab.2byteproj.files/font.bin: the project opens without a word |
| MissingCommitsAreSilent | 144 | file cut short: after 1683 of 4388 bytes: the next save wrote over the damaged file, and no copy is left |
| FailedCommitCountsAsDone | 990 | disk full: at operation 8: commit Some(1) was reported as saved, the file ends at 0 |

14 of 14 noticed
