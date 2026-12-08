# Privacy And Monitoring

SmartLab Guardian does not capture raw keystrokes. SmartLab Guardian does not record passwords. SmartLab Guardian does not capture screenshots. SmartLab Guardian does not upload file contents.

The activity monitor records only combined Windows last-user-interaction time and idle duration. File monitoring records operation and path metadata only, is disabled by default, and watches only configured directories. It never opens, hashes, copies, or uploads file contents.

Web monitoring detects supported browser processes. Safe real-time URL extraction is not provided by the Windows process APIs used here; therefore the default adapter reports browser metadata with empty domain/path fields. No HTTPS interception, root certificate, cookie, token, form, password, or credential access is used. URL-capable browser adapters must remain separate and privacy-reviewed.

Application-session and workstation activity are not used to infer student identity. For a restricted-application security event, the Agent records the active Windows username. That username is visible through the API only to `LAB_ADMIN` and `SUPER_ADMIN`; it is redacted for Faculty, Lab Assistants, and Subject Teachers. Security events and their username-bearing activity attribution are retained for 30 days.

Administrator mode remains a temporary authenticated session. Monitoring continues while an administrator session is active.

The optional SmartLab Lab Pages extension reports the active tab on configured websites through the lab backend. It checks that the workstation is in an active schedule before submitting a URL. It drops fragments and query parameters, with an exception for the validated YouTube video ID on watch pages. The Intelligence page shows these records to authorized lab staff. URLs stay on the lab backend and are excluded from Gemini requests.

## Privacy Policy Matrix

| Category | Status | Data | Default | Sensitivity |
| --- | --- | --- | --- | --- |
| Application | Enabled | Process/application session metadata | Enabled | Activity metadata |
| Activity | Enabled | Last user interaction and idle duration | Enabled | Activity metadata |
| URL | Limited | Browser presence; domain/path unavailable in the default adapter | Disabled | Activity metadata |
| File access | Limited | Configured-path operation and path metadata | Disabled | Activity metadata |
| Typed content | Disabled pending approval | No content collected | Disabled | Content data |
| Screenshot | Disabled | None | Disabled | Content data |
| Camera | Disabled | None | Disabled | Content data |
| Microphone | Disabled | None | Disabled | Content data |

Operational telemetry includes CPU, memory, disk, network counters, and uptime. Activity metadata describes application, browser, file-operation, and idle state events without content. Content data, including typed text and document contents, is not collected.

FILE_OPEN is not emitted by the current watchdog adapter. Reliable open auditing with process attribution would require a separate Windows audit/integration design and is not implemented here. The current file event process attribution is `null` unless a future adapter can establish it reliably; the monitor never guesses.
