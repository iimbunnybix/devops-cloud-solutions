# DevOps & Cloud Solutions

Real reliability and operations problems (retry storms, alerting, deployments, cost, observability), each with root cause, a working Python fix and tests.

Every problem folder has the same structure:

| File | Contents |
|---|---|
| `README.md` | The incident or requirement, root cause, solution and trade-offs |
| `solution.py` | Working implementation (Python standard library only) |
| `test_solution.py` | Tests that reproduce the problem and prove the fix |

## Problems

<!-- INDEX:START -->
| # | Problem |
|---|---|
| 001 | [Database recovers from a 2-minute blip, then goes down again under a retry storm](problems/001-retry-storm-backoff-jitter) |
| 002 | [On-call is paged 30 times a week for noise, yet missed a real 40-minute outage](problems/002-slo-burn-rate-alerting) |
| 003 | [Canary passed its health gate, then the full rollout quadrupled checkout errors](problems/003-canary-analysis-gate) |
| 004 | [Database volume filled up with no warning, while another server's disk alert paged every night for months](problems/004-disk-full-forecast-alert) |
| 005 | [Every mobile client failed to connect to the payments API at 09:34 because its TLS certificate had expired](problems/005-tls-certificate-expiry-monitor) |
| 006 | [A routine deploy silently undid an emergency memory fix, and the service started OOM-crashing again](problems/006-config-drift-detection) |
| 007 | [The nightly database backup had not run for three weeks, and nobody was alerted](problems/007-cron-dead-mans-switch) |
| 008 | [Search API replica count sawtoothed all day and p99 latency spiked every few minutes](problems/008-autoscaler-flapping-stabilization) |
| 009 | [The database failed over in under a minute, but the order service kept erroring for two hours until it was restarted](problems/009-stale-dns-cache-after-failover) |
| 010 | [The storage bill climbed every month after CI moved to per-PR environments, and the first cleanup script deleted a production volume](problems/010-orphaned-cloud-resources-cost) |
| 011 | [Every deploy caused a burst of 502s, so the team stopped deploying during business hours](problems/011-graceful-shutdown-connection-draining) |
| 012 | [The latency dashboard said p99 was 275 ms while customers on one host waited over two seconds](problems/012-averaged-percentiles-hide-latency) |
| 013 | [A ten-minute database slowdown took the whole API down, and it stayed down after the database recovered](problems/013-liveness-probe-dependency-restart-storm) |
| 014 | [A deploy broke coupon checkout for two days, while the error-rate dashboard looked normal](problems/014-new-error-fingerprint-after-deploy) |
| 015 | [One database outage paged the on-call engineer 310 times in ten minutes](problems/015-alert-dedup-grouping) |
| 016 | [Users on one region were logged out with "token issued in the future" while logs showed replies arriving before requests](problems/016-clock-skew-drift-detection) |
| 017 | [Checkout returned 503s for 20 minutes every time a release went out during the evening peak](problems/017-rolling-deploy-capacity-batches) |
| 018 | [Payment errors vanished from the logs during an incident while the logging bill tripled](problems/018-log-flood-per-callsite-limit) |
| 019 | [Shoppers saw the checkout page flip between the old and new design on every reload during a "20%" rollout](problems/019-sticky-feature-flag-rollout) |
| 020 | [Every page on the site returned 503 for 40 seconds while all web servers were actually up](problems/020-health-check-panic-threshold) |
| 021 | [`df` said /var was 100% full, but `du` could only find 37 GiB of files](problems/021-deleted-open-log-files-disk-full) |
| 022 | [Backups had shown "succeeded" every night for weeks, but the first restore found empty files](problems/022-unverified-backup-restore-check) |
| 023 | [Error-rate alert stayed quiet while a restarted pod failed half its requests, and the traffic panel showed a negative request rate](problems/023-counter-reset-rate-spike) |
| 024 | [Login was down for every user during a single-zone power outage, although the service ran six replicas](problems/024-zone-spread-single-az-outage) |
| 025 | [Rolling back a bad release made the outage worse: the old version crashed on every request](problems/025-rollback-unsafe-schema-migration) |
| 026 | [On-call lowered the database connection limit during an incident, but the next deploy overloaded the database again](problems/026-config-typo-silent-default) |
| 027 | [Accounting received the same invoices several times whenever the database was slow, because the 5-minute export started on top of itself](problems/027-overlapping-scheduled-job-runs) |
| 028 | [Checkout failed with "password authentication failed" for 20 minutes during a routine database password rotation](problems/028-db-password-rotation-outage) |
| 029 | [Web servers failed every login with "No space left on device" while the disk dashboard showed 41% used](problems/029-inode-exhaustion-disk-alert) |
| 030 | [Checkout was down for 40 minutes during a database maintenance window, and on-call never got the page](problems/030-overbroad-maintenance-silence) |
| 031 | [Checkout failed for an hour after a deploy, and the error-rate alert stayed green because its metrics had disappeared](problems/031-alert-no-data-treated-as-healthy) |
| 032 | [Customers were charged twice on the night the clocks went back, and in spring the daily finance report never arrived](problems/032-dst-local-time-cron-double-run) |
| 033 | [Every scale-out and every deploy caused a p99 latency spike and a burst of timeouts on the newest instances](problems/033-load-balancer-slow-start-cold-instances) |
| 034 | [Half the fleet ran a different build of the same release, and rolling back did not bring the old code back](problems/034-mutable-image-tag-mixed-fleet) |
| 035 | [A "rename only" infrastructure pull request deleted the production orders database](problems/035-iac-rename-destroys-database) |
| 036 | [The API slowed to a crawl every afternoon while its CPU graph showed only 30%](problems/036-burstable-cpu-credit-exhaustion) |
| 037 | [Marketing emails arrived three hours late while the autoscaler said the workers were idle](problems/037-cpu-autoscaling-io-bound-queue-backlog) |
| 038 | [Login went down twice during a routine Kubernetes node upgrade](problems/038-node-drain-without-disruption-budget) |
| 039 | [On-call was woken at 3 a.m. for "50% errors" when only two requests had arrived](problems/039-error-ratio-alert-low-traffic-noise) |
| 040 | [Image workers were OOMKilled over and over under load, although each one planned to use only "half the memory"](problems/040-cache-sized-from-host-ram-oomkilled) |
| 041 | [Every dashboard and alert went blank an hour after a release added user_id to a request metric](problems/041-metric-label-cardinality-explosion) |
| 042 | [After a data-center migration, a quarter of traffic kept reaching the old servers for almost a day](problems/042-dns-ttl-lowered-too-late-cutover) |
| 043 | ["Checkout traffic dropped 30%" paged every other minute while traffic was perfectly flat](problems/043-traffic-drop-alert-on-unfinished-minute) |
| 044 | [After a certificate renewal the mobile app and partner integrations failed with "unable to get local issuer certificate", while the website worked in every browser](problems/044-tls-renewal-missing-intermediate-chain) |
| 045 | [Edge proxies crashed with "Expecting value: line 1 column 1" a few seconds into every routing deploy](problems/045-non-atomic-config-write-partial-read) |
| 046 | [The status page said 90% available while 40% of requests in our busiest region were failing](problems/046-unweighted-region-availability-hides-outage) |
| 047 | [The metrics server timed out at the top of every hour, and was idle for the other 59 minutes](problems/047-fleet-cron-thundering-herd-splay) |
| 048 | [Checkout failed every payment with 401 an hour after a "successful" API key rotation](problems/048-config-change-no-rollout-stale-secret) |
| 049 | [Checkout was down for 40 minutes while the uptime dashboard stayed at 100%](problems/049-uptime-check-follows-redirect-to-maintenance-page) |
| 050 | [After shipping 1.10.0, "deploy latest" kept rolling production back to 1.9.1](problems/050-string-sorted-versions-deploy-old-release) |
| 051 | [Just after midnight on 1 January the "checkout errors" alert went silent while payments were failing](problems/051-syslog-missing-year-new-year-errors-dated-future) |
| 052 | [The database got corrupted and the newest restorable backup had been deleted three days earlier](problems/052-retention-counts-failed-backups-deletes-last-good) |
| 053 | [An approved infrastructure change quietly undid a teammate's emergency scale-up](problems/053-stale-saved-plan-reverts-teammates-change) |
| 054 | [Customers got a "monthly" account statement every Monday](problems/054-cron-day-of-month-and-weekday-run-every-monday) |
| 055 | [On-call set RECOMMENDATIONS_ENABLED=false to stop a failing feature, but it stayed on for another 40 minutes](problems/055-env-flag-false-string-is-truthy) |
| 056 | [A database alert paged at 02:14 on Sunday and nobody answered for seven hours](problems/056-on-call-swap-leaves-rotation-gap) |
| 057 | [The emergency rollback deployed a release that had never run in production, and the second rollback brought the broken release back](problems/057-rollback-picks-previous-build-never-deployed) |
| 058 | [Workers kept getting OOM-killed while the memory dashboard showed a flat 45% and the 90% alert never fired](problems/058-scraped-gauge-misses-short-memory-spikes) |
| 059 | [Clients saw a handful of random 502s every hour from a healthy service, never reproducible and never in the app logs](problems/059-backend-keepalive-shorter-than-lb-idle-random-502s) |
| 060 | [Half of all checkouts failed for an hour, yet the availability dashboard read 99.5% and the SLO alert never fired](problems/060-health-check-traffic-dilutes-availability-sli) |
| 061 | [An auditor asked for the log line of a captured payment and it was in neither app.log nor app.log.1](problems/061-copytruncate-log-rotation-drops-lines) |
| 062 | [A three-hour checkout outage paged nobody because the alert said severity "Critical" instead of "critical"](problems/062-severity-label-case-change-sends-pages-to-null-receiver) |
| 063 | [On-call was woken by 42 "site down" pages in a month, and customers never saw an outage](problems/063-single-location-uptime-check-pages-on-regional-blip) |
| 064 | [The database migration failed, CI showed the deploy step green, and the new release crashed on a missing column](problems/064-piped-command-failure-masked-deploy-reports-success) |
| 065 | [Removing one unused queue from the config made the plan destroy and recreate four live queues, and their unread messages were lost](problems/065-count-indexed-queue-list-removal-recreates-every-later-queue) |
| 066 | [After peering the new analytics VPC, connections to the office VPN and a partner network timed out](problems/066-hand-picked-vpc-cidr-overlaps-peered-network-traffic-black-holed) |
| 067 | [At peak traffic the pricing service failed 1 in 5 calls with "Cannot assign requested address" while the upstream was idle](problems/067-ephemeral-port-exhaustion-time-wait) |
| 068 | [One web server returned 502 for 10% of all requests for two hours while the load balancer reported every target healthy](problems/068-static-health-check-file-keeps-dead-app-in-rotation) |
| 069 | [Checkout errors stayed near 8% for two hours and the error-rate alert never fired](problems/069-alert-pending-duration-resets-on-brief-dips) |
| 070 | [Users reported a slow search API for a week while the 300 ms latency SLO dashboard stayed at 99.6%](problems/070-slo-threshold-between-histogram-buckets) |
| 071 | [After the nightly log rotation, the first hour of access logs was missing from search on random hosts](problems/071-log-shipper-inode-reuse-resumes-at-old-offset) |
| 072 | [The pipeline marked checkout v42 "deployed" in 0 seconds while every v42 pod was crash-looping](problems/072-rollout-done-check-counts-old-revision-pods) |
| 073 | [On-call was paged every minute all night by an error alert while nothing was failing](problems/073-log-alert-substring-error-matches-errors-zero) |
| 074 | [Search returned errors for almost two hours while the auto-remediation bot restarted it 110 times and paged no one](problems/074-auto-restart-remediation-loops-without-paging) |
| 075 | [The incident timeline showed the database failing over nine hours after the app errors it caused](problems/075-local-time-log-timestamps-misorder-incident-timeline) |
| 076 | [Every write to the config store failed for 35 seconds during a "zero-downtime" rolling restart](problems/076-rolling-restart-breaks-quorum-before-node-rejoins) |
| 077 | [Checkout returned errors for 20 minutes and the error-rate alert never fired](problems/077-rate-window-shorter-than-scrape-interval-alert-never-fires) |
| 078 | [Two big outages three days apart, and the error-budget policy never froze a single deploy](problems/078-calendar-month-error-budget-resets-mid-incident) |
| 079 | [Security fix "deployed everywhere" but the 3-host admin pool was still running the old build a week later](problems/079-percent-batch-size-rounds-to-zero-small-pools-never-deploy) |
| 080 | [New sidecar's pods stuck in ContainerCreating: "memory: 512m" passed the linter but meant half a byte](problems/080-memory-limit-512m-means-millibytes-pods-never-start) |
| 081 | [Payment timeouts during an incident left no trace in the logs after "1% log sampling" was switched on](problems/081-uniform-log-sampling-drops-rare-errors) |
| 082 | [Every evening scale-in restarted customers' video exports from zero, doubling wait times](problems/082-scale-in-terminates-busy-workers-mid-job) |
| 083 | [API p99 latency jumped past 100 ms while the pods' CPU dashboard showed them at a third of their limit](problems/083-cpu-limit-throttling-p99-latency-at-low-average-cpu) |
| 084 | [Error-rate alerts fired 30 times too often, and every stack trace showed up as dozens of unrelated "errors"](problems/084-multiline-stack-traces-split-into-many-log-events) |
| 085 | [After a six-hour scheduler outage, 72 copies of the usage-sync job started in the same second](problems/085-scheduler-catch-up-fires-every-missed-run-at-once) |
| 086 | [A 50% traffic bump scaled the checkout service from 10 to 50 pods in four minutes, then back to 15](problems/086-new-pod-warmup-cpu-triggers-runaway-scale-out) |
| 087 | [A production checkout outage never paged because the staging cluster was switched off](problems/087-inhibit-rule-without-equal-labels-staging-outage-mutes-prod-pages) |
| 088 | [The load test reported p99 = 5 ms, then real users hit 2-second freezes in production](problems/088-load-test-coordinated-omission-hides-multi-second-stalls) |
| 089 | [On-call was paged 17 times in one hour for a single checkout incident](problems/089-error-rate-hovering-at-threshold-pages-on-call-17-times) |
| 090 | [A pricing hotfix vanished from production 3 minutes after it was deployed](problems/090-slow-pipeline-for-older-commit-finishes-last-rolls-prod-back) |
| 091 | [A third of checkouts were rejected for an hour, but the availability SLO dashboard read 99.84%](problems/091-load-shedder-429s-counted-as-client-errors-slo-shows-99-9) |
| 092 | [Customers hit certificate errors on one connection in four while the expiry monitor said 61 days left](problems/092-cert-monitor-checks-one-dns-record-stale-node-serves-expiring-cert) |
| 093 | [A one-line routing-rule change took down all six regions at the same minute, leaving nowhere to fail over](problems/093-global-config-push-breaks-every-region-at-once) |
| 094 | [One region went down and took the other two with it, although every region's capacity dashboard was green at 65%](problems/094-region-failover-overloads-survivor-cascading-outage) |
| 095 | [Checkout latency climbed for three hours during a flash sale, with the autoscaler stuck at its max and no one paged](problems/095-autoscaler-pinned-at-max-replicas-nobody-paged) |
| 096 | [The nightly "delete stale preview namespaces" script wiped twelve production services](problems/096-preview-cleanup-script-ran-against-production-context) |
| 097 | [Queue-depth alert paged on-call every night at 02:00, but a stuck consumer went unnoticed for 84 minutes](problems/097-queue-depth-alert-pages-nightly-batch-misses-stuck-consumer) |
| 098 | [5% of photo uploads failed for an hour while the fleet disk alert showed 57% and stayed green](problems/098-fleet-average-disk-alert-hides-one-full-host) |
| 099 | [Log disk filled up on the API hosts even though cleanup "only kept 7 log files"](problems/099-count-based-log-retention-one-debug-day-fills-disk) |
| 100 | [Control plane was back after a 2-hour outage, but half the agent fleet stayed offline for another hour](problems/100-uncapped-reconnect-backoff-fleet-offline-hours-after-recovery) |
| 101 | [Pods stuck in ImagePullBackOff during a node upgrade because the registry cleanup had deleted the image production was running](problems/101-pods-stuck-in-imagepullbackoff-after-registry-cleanup-deleted-the-running-image) |
| 102 | [On-call acknowledged a warning at 2 a.m., and nobody was paged again as it became a three-hour outage](problems/102-on-call-acknowledged-a-warning-at-2am-and-nobody-was-paged-as-it-became-a-three-hour-outage) |
| 103 | [Scale-out during a traffic spike added no capacity: new instances were killed while booting](problems/103-scale-out-during-a-traffic-spike-added-no-capacity-new-instances-were-killed-while-booting) |
| 104 | [Every deploy took 30 seconds per pod and dropped requests: the app never received SIGTERM](problems/104-every-deploy-took-30-seconds-per-pod-and-dropped-requests-the-app-never-received-sigterm) |
| 105 | [Release 1.10 was deployed as 1.1 and Norway vanished from the rollout: the config loader guessed types](problems/105-release-1-10-was-deployed-as-1-1-and-norway-vanished-because-the-config-loader-guessed-types) |
| 106 | [Re-running the provisioning script after a timeout created duplicate load balancers and doubled the bill](problems/106-rerunning-the-provisioning-script-after-a-timeout-created-duplicate-load-balancers-and-doubled-the-bill) |
| 107 | [Customers were charged twice when one payment pod slowed down, because the load balancer retried POST requests](problems/107-customers-were-charged-twice-when-one-payment-pod-slowed-down-because-the-load-balancer-retried-post-requests) |
| 108 | [Nightly invoice job silently stopped running for weeks after one OOM kill left its lock file behind](problems/108-nightly-invoice-job-silently-stopped-running-for-weeks-after-one-oom-kill-left-its-lock-file-behind) |
| 109 | [Hourly backups all succeeded on time, but the restore lost nine hours of orders because they came from a stalled replica](problems/109-hourly-backups-all-succeeded-on-time-but-the-restore-lost-nine-hours-of-orders-because-they-came-from-a-stalled-replica) |
| 110 | [Scaled checkout from 3 to 9 pods, but the new pods got no traffic because clients kept their old HTTP/2 connections](problems/110-scaled-checkout-from-3-to-9-pods-but-the-new-pods-got-no-traffic-because-clients-kept-their-old-http2-connections) |
| 111 | [Every release failed its canary because brand-new pods were compared with pods warmed up for days](problems/111-every-release-failed-its-canary-because-brand-new-pods-were-compared-with-pods-warmed-up-for-days) |
| 112 | [The old checkout came back for everyone when the feature flag service went down](problems/112-the-old-checkout-came-back-for-everyone-when-the-feature-flag-service-went-down) |
| 113 | [Restarting a small report service shut down the production database on the same server](problems/113-stale-pid-file-stop-script-kills-the-database) |
| 114 | [After a ten-minute power cut the platform stayed down for hours, because each service waited for another one to start](problems/114-services-that-need-each-other-cannot-start-after-a-full-outage) |
| 115 | [The nightly backup job deleted the whole backup on the same night the data disk failed to mount](problems/115-mirror-of-an-unmounted-disk-deletes-the-backup) |
| 116 | [600 waiting jobs started 100 workers, because every new worker made the queue look longer](problems/116-queue-length-summed-over-workers-scales-to-maximum) |
| 117 | [Canary meant for 1% of traffic took 25% because traffic followed pod counts](problems/117-canary-meant-for-1-percent-of-traffic-took-25-percent-because-traffic-followed-pod-counts) |
| 118 | [p99 latency looked better than ever during an outage because instant errors were counted](problems/118-p99-latency-looked-better-than-ever-during-an-outage-because-instant-errors-were-counted) |
| 119 | [Every call to the payment provider sent eight DNS queries because ndots:5 tried cluster search domains first](problems/119-every-call-to-the-payment-provider-sent-eight-dns-queries-because-ndots-5-tried-cluster-search-domains-first) |
| 120 | [Disk alert at 95% never fired before the database ran out of space, because 5% was reserved for root](problems/120-disk-alert-at-95-percent-never-fired-before-the-database-ran-out-of-space-because-5-percent-was-reserved-for-root) |
| 121 | [Release cleanup with an empty variable deleted every release, including the live one](problems/121-release-cleanup-with-an-empty-variable-deleted-every-release-including-the-live-one) |
| 122 | [Flapping alert kept restarting the escalation timer, and the secondary on-call was never paged](problems/122-flapping-alert-kept-restarting-the-escalation-timer-and-the-secondary-was-never-paged) |
| 123 | [A 40-second database restart took the order service down until somebody started it by hand](problems/123-service-stayed-down-after-a-40-second-database-restart-because-systemd-gave-up-restarting-it) |
| 124 | [The rollout hung with "pending" pods although the dashboard showed 40 free CPUs](problems/124-pods-stayed-pending-with-40-free-cpus-because-no-single-node-had-enough-room) |
| 125 | [Payment workers were down for six hours and the process check stayed green because it matched its own grep](problems/125-payment-workers-were-down-for-six-hours-and-the-process-check-stayed-green-because-it-matched-its-own-grep) |
| 126 | [Card terminals rejected the renewed certificate as "not yet valid" because it was deployed the second it was issued](problems/126-card-terminals-rejected-the-renewed-certificate-as-not-yet-valid-because-it-was-deployed-the-second-it-was-issued) |
| 127 | [Memory alert paged every night at 95% while the real leak went unnoticed, because page cache was counted](problems/127-memory-alert-paged-every-night-at-95-percent-while-the-real-leak-went-unnoticed-because-page-cache-was-counted) |
| 128 | [Request-rate graph showed 50,000 requests a second for a service handling 30, because metrics were scraped through the load balancer](problems/128-request-rate-graph-showed-50000-requests-a-second-for-a-service-handling-30-because-metrics-were-scraped-through-the-load-balancer) |
| 129 | [Deploy reported success for a broken proxy config, and the proxy failed to start days later on reboot](problems/129-deploy-reported-success-for-a-broken-proxy-config-and-the-proxy-failed-to-start-days-later-on-reboot) |
| 130 | [Orders queued for hours while the health check stayed green, because only the web thread was checked](problems/130-orders-queued-for-hours-while-the-health-check-stayed-green-because-only-the-web-thread-was-checked) |
| 131 | [Restore drill failed for a third of retained backups because key rotation deleted the keys they were encrypted with](problems/131-restore-drill-failed-for-a-third-of-retained-backups-because-key-rotation-deleted-the-keys-they-were-encrypted-with) |
| 132 | [Bad release reached every user because the rollout advanced every minute and error metrics arrived three minutes late](problems/132-bad-release-reached-every-user-because-the-rollout-advanced-every-minute-and-error-metrics-arrived-three-minutes-late) |
| 133 | [Job scheduled "every 45 minutes" ran 15 minutes apart and overlapped itself, because cron steps restart every hour](problems/133-job-scheduled-every-45-minutes-ran-15-minutes-apart-and-overlapped-itself-because-cron-steps-restart-every-hour) |
| 134 | [p99 latency nearly doubled on the dashboard during a rolling deploy, because old and new pods used different histogram buckets](problems/134-p99-latency-nearly-doubled-on-the-dashboard-during-a-rolling-deploy-because-old-and-new-pods-used-different-histogram-buckets) |
| 135 | [New EU API hostname failed TLS on every phone while the certificate monitor was green, because it matched wildcards like shell globs](problems/135-new-eu-api-hostname-failed-tls-on-every-phone-while-the-certificate-monitor-was-green-because-it-matched-wildcards-like-shell-globs) |
| 136 | [Backup disk filled up unnoticed, because the disk check split df output on spaces and skipped the mount with a space in its name](problems/136-backup-disk-filled-up-unnoticed-because-the-disk-check-split-df-output-on-spaces-and-skipped-the-mount-with-a-space-in-its-name) |
| 137 | [Proxy sent plain HTTP to TLS-only backends after a config reload with one typo applied half of the new settings](problems/137-proxy-sent-plain-http-to-tls-only-backends-after-a-config-reload-with-one-typo-applied-half-of-the-new-settings) |
| 138 | [Upload workers died daily with "Too many open files", because every malformed file left its descriptor open](problems/138-upload-workers-died-daily-with-too-many-open-files-because-every-malformed-file-left-its-descriptor-open) |
| 139 | [Error alert paged all weekend and never resolved, while a crash-looping pod never paged, because it thresholded the cumulative error counter](problems/139-error-alert-paged-all-weekend-and-never-resolved-because-it-thresholded-the-cumulative-error-counter) |
| 140 | [Log error alert paged after a shipper backlog and stayed silent during a real outage, because it counted logs by arrival time](problems/140-log-error-alert-paged-after-a-shipper-backlog-and-stayed-silent-during-a-real-outage-because-it-counted-logs-by-arrival-time) |
| 141 | [Every image build reinstalled all dependencies for nine minutes, even for a one-line fix, because the Dockerfile copied the source before pip install](problems/141-every-image-build-reinstalled-all-dependencies-for-nine-minutes-because-the-dockerfile-copied-the-source-before-pip-install) |
| 142 | [A 100-millisecond migration took checkout down for four minutes, because ALTER TABLE queued behind a long report query](problems/142-a-100-millisecond-migration-took-checkout-down-for-four-minutes-because-alter-table-queued-behind-a-long-report-query) |
| 143 | [Every payment request failed with "invalid signature" after a routine key rotation, because the new secret file ended with a newline](problems/143-every-payment-request-failed-with-invalid-signature-after-a-key-rotation-because-the-new-secret-file-ended-with-a-newline) |
| 144 | [A release that crashed 20 seconds after startup reached every server, because the deploy gate passed on the first healthy probe](problems/144-a-release-that-crashed-after-20-seconds-reached-every-server-because-the-deploy-gate-passed-on-the-first-healthy-probe) |
| 145 | [Uptime check stayed green through a 40-minute outage because the CDN served a cached copy of the health endpoint](problems/145-uptime-check-stayed-green-through-a-40-minute-outage-because-the-cdn-served-a-cached-copy-of-the-health-endpoint) |
| 146 | [Half the fleet crashed after a deploy because a truncated download of the release tarball was installed without checksum verification](problems/146-half-the-fleet-crashed-after-a-deploy-because-a-truncated-download-of-the-release-tarball-was-installed-without-checksum-verification) |
| 147 | [Nightly database backup never ran and old backups were never cleaned up, because an unescaped percent sign in the crontab cut the command short](problems/147-nightly-database-backup-never-ran-and-old-backups-were-never-cleaned-up-because-an-unescaped-percent-sign-in-the-crontab-cut-the-command-short) |
| 148 | [Broken release was rolled out to every pod because the smoke test through the load balancer got 200s from the old pods](problems/148-broken-release-was-rolled-out-to-every-pod-because-the-smoke-test-through-the-load-balancer-got-200s-from-the-old-pods) |
<!-- INDEX:END -->

## Run the tests

```bash
python run_tests.py                       # all problems
cd problems/<folder> && python -m unittest -v
```

Requires Python 3.10+. No third-party packages.

## Author

Hrishikesh Jadhav
