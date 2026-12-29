# hassnvr detektor

Runs a small person and animal model (YOLO11n, Ultralytics, AGPL-3.0) for hassnvr. Pictures come from hassnvr on the same
machine, are held in memory only, and never leave it. There is no port on the network.

1. Install and start this add-on, and switch on *Watchdog*.
2. In hassnvr's configuration, switch on `detector`, and restart hassnvr.

About 0.6 s per picture on a Raspberry Pi 4 with two threads. The add-on refuses work when the machine has less than
300 MB of memory left, and restarts itself if it ever uses more than 800 MB.
