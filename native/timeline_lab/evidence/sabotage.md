# 故意破壞正式存檔程式

原版已有 6 個失敗；每一行是破壞之後「多出來」的失敗。

```
as it is: 6 fail (test_a_damaged_automatic_save_is_not_offered, test_another_program_that_saves_meanwhile_is_never_lost)
the old file is moved away before the new one is there: 9 more fail (test_a_save_cut_off_at_any_step_leaves_one_of_the_two_versions, test_another_program_that_saves_meanwhile_is_noticed_up_to_the_last_step, test_opening_after_a_crash_can_itself_be_cut_off)
a file that could not be written completely is published: 3 more fail (test_a_full_disk_is_reported_and_changes_nothing)
the old file is deleted before the new one takes its name: 9 more fail (test_a_save_cut_off_at_any_step_leaves_one_of_the_two_versions, test_another_program_that_saves_meanwhile_is_noticed_up_to_the_last_step, test_opening_after_a_crash_can_itself_be_cut_off)
an unfinished rename is never finished: 6 more fail (test_a_save_cut_off_at_any_step_leaves_one_of_the_two_versions, test_opening_after_a_crash_can_itself_be_cut_off)
nobody looks whether another program saved: 3 more fail (test_another_program_that_saves_meanwhile_is_noticed_up_to_the_last_step)
a damaged file opens as an empty project: 3 more fail (test_a_damaged_project_is_reported_and_the_previous_save_can_be_put_back)
```
