import unittest

from solution import (effective_command, fix_crontab, lint_crontab, lint_crontab_line,
                      naive_backup_line, parse_cron_command, split_crontab_line)

BACKUP_LINE = naive_backup_line("shop", "/backups")
INTENDED_COMMAND = split_crontab_line(BACKUP_LINE)[1]

CRONTAB = "\n".join([
    "# m h dom mon dow command",
    "MAILTO=ops@example.com",
    "",
    BACKUP_LINE,
    "*/5 * * * * /usr/local/bin/check-queue",
])


class ReproduceProblem(unittest.TestCase):
    def test_cron_runs_only_the_text_before_the_first_percent_sign(self):
        self.assertEqual(effective_command(BACKUP_LINE).command,
                         "pg_dump shop | gzip > /backups/shop-$(date +")

    def test_effective_command_has_an_unclosed_command_substitution(self):
        command = effective_command(BACKUP_LINE).command
        # sh refuses to run it at all: "$(" is opened but never closed.
        self.assertEqual(command.count("$("), 1)
        self.assertEqual(command.count(")"), 0)

    def test_cleanup_step_is_sent_to_stdin_instead_of_running(self):
        parsed = effective_command(BACKUP_LINE)
        self.assertNotIn("find /backups", parsed.command)
        self.assertIn("find /backups", parsed.stdin)

    def test_each_later_percent_sign_starts_a_new_stdin_line(self):
        stdin = effective_command(BACKUP_LINE).stdin
        self.assertEqual(stdin.split("\n")[:2], ["Y-", "m-"])
        self.assertTrue(stdin.split("\n")[2].startswith("d).sql.gz && find"))


class FixEscapePercentSigns(unittest.TestCase):
    def test_linter_counts_three_unescaped_percent_signs_in_the_backup_line(self):
        self.assertEqual(lint_crontab_line(BACKUP_LINE).unescaped_percent_signs, 3)

    def test_linter_shows_the_command_cron_would_really_run(self):
        self.assertEqual(lint_crontab_line(BACKUP_LINE).effective_command,
                         "pg_dump shop | gzip > /backups/shop-$(date +")

    def test_fixed_line_runs_the_whole_intended_command(self):
        fixed = lint_crontab_line(BACKUP_LINE).fixed_line
        self.assertEqual(effective_command(fixed).command, INTENDED_COMMAND)

    def test_fixed_line_sends_nothing_to_stdin(self):
        fixed = lint_crontab_line(BACKUP_LINE).fixed_line
        self.assertIsNone(effective_command(fixed).stdin)

    def test_fixed_line_escapes_the_date_format(self):
        fixed = lint_crontab_line(BACKUP_LINE).fixed_line
        self.assertIn(r"$(date +\%Y-\%m-\%d)", fixed)

    def test_already_escaped_percent_is_left_alone(self):
        line = r"0 3 * * * tar czf /backups/etc-$(date +\%F).tgz /etc"
        result = lint_crontab_line(line)
        self.assertEqual(result.unescaped_percent_signs, 0)
        self.assertEqual(result.fixed_line, line)

    def test_escaped_percent_reaches_the_shell_as_a_plain_percent(self):
        parsed = parse_cron_command(r"date +\%F")
        self.assertEqual(parsed.command, "date +%F")

    def test_fixing_a_fixed_line_changes_nothing(self):
        fixed = lint_crontab_line(BACKUP_LINE).fixed_line
        self.assertEqual(lint_crontab_line(fixed).fixed_line, fixed)

    def test_line_without_percent_has_no_findings_and_no_stdin(self):
        line = "*/5 * * * * /usr/local/bin/check-queue"
        self.assertEqual(lint_crontab_line(line).advice, [])
        self.assertIsNone(effective_command(line).stdin)

    def test_multiple_percent_signs_each_become_a_stdin_line(self):
        parsed = parse_cron_command("mail -s report ops%line one%line two")
        self.assertEqual(parsed.command, "mail -s report ops")
        self.assertEqual(parsed.stdin, "line one\nline two")

    def test_trailing_percent_gives_empty_stdin_rather_than_none(self):
        self.assertEqual(parse_cron_command("cat%").stdin, "")

    def test_double_backslash_does_not_escape_the_percent_after_it(self):
        parsed = parse_cron_command("echo \\\\%rest")
        self.assertEqual(parsed.command, "echo \\\\")
        self.assertEqual(parsed.stdin, "rest")

    def test_other_backslashes_are_kept_unchanged(self):
        self.assertEqual(parse_cron_command(r"grep 'a\.b' log").command, r"grep 'a\.b' log")

    def test_nickname_schedule_is_parsed(self):
        self.assertEqual(effective_command("@daily date +%F").command, "date +")

    def test_long_command_is_advised_to_move_into_a_script(self):
        advice = lint_crontab_line(BACKUP_LINE).advice
        self.assertIn("move this command into a script and call the script from cron", advice)

    def test_crontab_lint_skips_comments_environment_and_clean_entries(self):
        findings = lint_crontab(CRONTAB)
        self.assertEqual([result.line for result in findings], [BACKUP_LINE])

    def test_fixed_crontab_keeps_comments_and_environment_lines(self):
        fixed = fix_crontab(CRONTAB).splitlines()
        self.assertEqual(fixed[:3], ["# m h dom mon dow command", "MAILTO=ops@example.com", ""])

    def test_fixed_crontab_has_no_unescaped_percent_signs_left(self):
        entries = fix_crontab(CRONTAB).splitlines()[3:]
        self.assertEqual([lint_crontab_line(line).unescaped_percent_signs for line in entries], [0, 0])

    def test_line_with_too_few_fields_is_rejected(self):
        with self.assertRaises(ValueError):
            split_crontab_line("0 2 * *")


if __name__ == "__main__":
    unittest.main()
