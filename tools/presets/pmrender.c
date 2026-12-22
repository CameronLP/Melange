/* pmrender: render a .milk preset offscreen with libprojectM 4 and save frames.
 *
 *   pmrender preset.milk out_prefix W H fps t1 [t2 ...]
 *
 * Feeds a synthetic 120 bpm beat (kick, bass line, hi-hat) as audio, steps time
 * deterministically, and writes out_prefix_<t>.ppm at each requested second.
 * All log messages (LOG[level]) and preset load failures go to
 * stderr. Exit code 2 if the preset failed to load.
 * Build: see tools/presets/build_pmrender.sh
 */
#include <SDL2/SDL.h>
#include <GL/gl.h>
#include <GL/glext.h>
#include <projectM-4/projectM.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static int failed = 0;
static void on_fail(const char *file, const char *msg, void *u) {
    (void)u; fprintf(stderr, "LOAD FAILED %s: %s\n", file, msg); failed = 1;
}
static void on_log(const char *msg, projectm_log_level lvl, void *u) {
    (void)u; fprintf(stderr, "LOG[%d] %s\n", (int)lvl, msg);
}
static unsigned rng = 12345;
static float noise(void) { rng = rng * 1103515245u + 12345u; return ((rng >> 9) & 0xffff) / 32768.0f - 1.0f; }

static float beat_sample(double t) {
    double b = fmod(t, 0.5), h = fmod(t + 0.25, 0.5), q = fmod(t, 0.25);
    double kick = 0.9 * sin(2 * M_PI * (50 + 90 * exp(-30 * b)) * b) * exp(-7 * b);
    int step = (int)(t / 0.25) % 8;
    static const double notes[8] = {55, 55, 82.4, 55, 73.4, 55, 98, 65.4};
    double bass = 0.3 * sin(2 * M_PI * notes[step] * t) * (q < 0.2 ? 1 : 0);
    double mid = 0.15 * sin(2 * M_PI * 440 * t + 3 * sin(2 * M_PI * 3 * t)) * (0.5 + 0.5 * sin(2 * M_PI * 0.125 * t));
    double hat = 0.15 * noise() * exp(-40 * h);
    return (float)(kick + bass + mid + hat);
}

int main(int argc, char **argv) {
    if (argc < 7) { fprintf(stderr, "usage: %s preset out_prefix W H fps t1 [t2...]\n", argv[0]); return 1; }
    const char *preset = argv[1], *prefix = argv[2];
    int W = atoi(argv[3]), H = atoi(argv[4]), fps = atoi(argv[5]);
    int nt = argc - 6; double *ts = malloc(sizeof(double) * nt); double tmax = 0;
    for (int i = 0; i < nt; i++) { ts[i] = atof(argv[6 + i]); if (ts[i] > tmax) tmax = ts[i]; }

    SDL_Init(SDL_INIT_VIDEO);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *win = SDL_CreateWindow("pmrender", 0, 0, W, H, SDL_WINDOW_OPENGL | SDL_WINDOW_HIDDEN);
    if (!win) { fprintf(stderr, "window: %s\n", SDL_GetError()); return 1; }
    SDL_GLContext ctx = SDL_GL_CreateContext(win);
    if (!ctx) { fprintf(stderr, "context: %s\n", SDL_GetError()); return 1; }

    PFNGLGENFRAMEBUFFERSPROC genfb = SDL_GL_GetProcAddress("glGenFramebuffers");
    PFNGLBINDFRAMEBUFFERPROC bindfb = SDL_GL_GetProcAddress("glBindFramebuffer");
    PFNGLFRAMEBUFFERTEXTURE2DPROC fbtex = SDL_GL_GetProcAddress("glFramebufferTexture2D");
    GLuint fbo, tex;
    glGenTextures(1, &tex); glBindTexture(GL_TEXTURE_2D, tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    genfb(1, &fbo); bindfb(GL_FRAMEBUFFER, fbo);
    fbtex(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);

    projectm_set_log_callback(on_log, false, NULL);
    projectm_set_log_level(PROJECTM_LOG_LEVEL_TRACE, false);
    projectm_handle pm = projectm_create();
    if (!pm) { fprintf(stderr, "projectm_create failed\n"); return 1; }
    projectm_set_window_size(pm, W, H);
    projectm_set_fps(pm, fps);
    projectm_set_mesh_size(pm, 64, 48);
    projectm_set_preset_duration(pm, 100000);
    projectm_set_hard_cut_enabled(pm, false);
    projectm_set_preset_locked(pm, true);
    projectm_set_preset_switch_failed_event_callback(pm, on_fail, NULL);
    projectm_set_frame_time(pm, 0);
    projectm_load_preset_file(pm, preset, false);

    int spf = 44100 / fps; float *pcm = malloc(sizeof(float) * 2 * spf);
    unsigned char *px = malloc((size_t)W * H * 4);
    long sample = 0; int nframes = (int)(tmax * fps) + 1;
    for (int f = 0; f <= nframes; f++) {
        double t = (double)f / fps;
        for (int i = 0; i < spf; i++) { float s = beat_sample((sample + i) / 44100.0); pcm[2*i] = s; pcm[2*i+1] = s; }
        sample += spf;
        projectm_pcm_add_float(pm, pcm, spf, PROJECTM_STEREO);
        projectm_set_frame_time(pm, t);
        bindfb(GL_FRAMEBUFFER, fbo);
        glViewport(0, 0, W, H);
        projectm_opengl_render_frame_fbo(pm, fbo);
        for (int k = 0; k < nt; k++) {
            if ((int)lround(ts[k] * fps) != f) continue;
            bindfb(GL_FRAMEBUFFER, fbo);
            glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, px);
            char path[4096]; snprintf(path, sizeof path, "%s_%g.ppm", prefix, ts[k]);
            FILE *o = fopen(path, "wb"); fprintf(o, "P6\n%d %d\n255\n", W, H);
            for (int y = H - 1; y >= 0; y--) for (int x = 0; x < W; x++) fwrite(px + ((size_t)y * W + x) * 4, 1, 3, o);
            fclose(o);
        }
    }
    projectm_destroy(pm);
    SDL_GL_DeleteContext(ctx); SDL_DestroyWindow(win); SDL_Quit();
    return failed ? 2 : 0;
}
