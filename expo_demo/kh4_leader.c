/* Netbots expo demo: Khepera IV leader.
 *
 * Drives a slow pattern and streams its wheel odometry to the laptop over UDP at 10 Hz:
 *     "seq t_ms x y theta v"   (metres, radians, m/s; frame = Khepera pose at start)
 *
 * Build ON the Khepera (or with the K-Team cross toolchain), the same way as your existing app:
 *     arm-...-gcc kh4_leader.c -o kh4_leader -lkhepera -lm      (copy flags from your app's Makefile)
 * Run:
 *     ./kh4_leader <laptop_ip> [circle|square|stream] [port]
 *         square : 1.5 m sides at ~0.15 m/s, turns in place (best for the demo: corner cutting)
 *         circle : ~0.95 m radius at ~0.15 m/s
 *         stream : no motion, only odometry (move it by hand, or by your own app)
 * Ctrl-C stops the motors.
 *
 * The libkhepera calls below follow the K-Team kh4 examples. If your existing app initialises the
 * robot differently, keep YOUR init lines and paste only the odometry + UDP parts.
 */
#include <khepera/khepera.h>
#include <arpa/inet.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

/* Geometry: check these against kh4.h on your robot (the header may define them already). */
#ifndef KH4_PULSE_TO_MM
#define KH4_PULSE_TO_MM 0.06805      /* mm of wheel travel per encoder pulse */
#endif
#ifndef KH4_WHEELS_DISTANCE
#define KH4_WHEELS_DISTANCE 105.4    /* mm between wheel contact points */
#endif

static knet_dev_t *dsPic;
static volatile int run = 1;

static void on_sigint(int s) { (void)s; run = 0; }

static long now_ms(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return tv.tv_sec * 1000L + tv.tv_usec / 1000;
}

/* speed units: about 0.678 mm/s per unit on the Khepera IV */
static void pattern(const char *mode, long t_ms, int *l, int *r) {
    if (!strcmp(mode, "stream")) { *l = *r = 0; return; }
    if (!strcmp(mode, "square")) {
        long ph = t_ms % 11400;                      /* 10 s straight (~1.5 m), ~1.4 s quarter turn */
        if (ph < 10000) { *l = 220; *r = 220; }
        else           { *l = -90; *r = 90; }
        return;
    }
    *l = 210; *r = 235;                              /* circle: ~150 mm/s, radius ~0.95 m */
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s <laptop_ip> [circle|square|stream] [port]\n", argv[0]); return 1; }
    const char *mode = argc > 2 ? argv[2] : "square";
    int port = argc > 3 ? atoi(argv[3]) : 5005;

    int sock = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in dst;
    memset(&dst, 0, sizeof dst);
    dst.sin_family = AF_INET;
    dst.sin_port = htons(port);
    if (inet_pton(AF_INET, argv[1], &dst.sin_addr) != 1) { fprintf(stderr, "bad IP\n"); return 1; }

    if (kh4_init(0, NULL) != 0) { fprintf(stderr, "kh4_init failed\n"); return 1; }
    dsPic = knet_open("Khepera4:dsPic", KNET_BUS_I2C, 0, NULL);
    if (!dsPic) { fprintf(stderr, "cannot open dsPic\n"); return 1; }
    signal(SIGINT, on_sigint);
    kh4_SetMode(kh4RegSpeed, dsPic);
    kh4_ResetEncoders(dsPic);

    int pl = 0, pr = 0, el, er, l, r;
    double x = 0, y = 0, th = 0, v = 0;
    long t0 = now_ms(), tp = t0;
    unsigned seq = 0;
    printf("streaming to %s:%d, mode %s; starting in 3 s\n", argv[1], port, mode);
    sleep(3);
    t0 = tp = now_ms();

    while (run) {
        long t = now_ms();
        pattern(mode, t - t0, &l, &r);
        kh4_set_speed(l, r, dsPic);

        kh4_get_position(&el, &er, dsPic);
        double dl = (el - pl) * KH4_PULSE_TO_MM / 1000.0, dr = (er - pr) * KH4_PULSE_TO_MM / 1000.0;
        pl = el; pr = er;
        double dc = 0.5 * (dl + dr), dth = (dr - dl) / (KH4_WHEELS_DISTANCE / 1000.0);
        x += dc * cos(th + 0.5 * dth);
        y += dc * sin(th + 0.5 * dth);
        th = atan2(sin(th + dth), cos(th + dth));
        double dt = (t - tp) / 1000.0;
        v = dt > 0 ? dc / dt : 0.0;
        tp = t;

        char buf[128];
        int n = snprintf(buf, sizeof buf, "%u %ld %.4f %.4f %.4f %.4f\n", seq++, t - t0, x, y, th, v);
        sendto(sock, buf, n, 0, (struct sockaddr *)&dst, sizeof dst);
        usleep(100000);                              /* 10 Hz, as in Netbots */
    }
    kh4_set_speed(0, 0, dsPic);
    kh4_SetMode(kh4RegIdle, dsPic);
    printf("\nstopped\n");
    return 0;
}
