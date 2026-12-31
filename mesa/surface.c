/* Exercise the same context and IOSurface import API as HakiOS EAGL.
 * No GL readback: validate the actual IOSurface memory after every fence. */
#include <CoreFoundation/CoreFoundation.h>
#include <IOSurface/IOSurfaceRef.h>
#include <GLES2/gl2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "board/gl.h"

enum { W = 256, H = 128 };
#define CHECK(test) do { if (!(test)) { printf("mesa-test: FAIL line %d %s\n", __LINE__, #test); exit(1); } } while (0)

static IOSurfaceRef
surface(void)
{
	CFMutableDictionaryRef props = CFDictionaryCreateMutable(NULL, 0,
	    &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	CHECK(props);
	const CFStringRef keys[] = { kIOSurfaceWidth, kIOSurfaceHeight, kIOSurfaceBytesPerElement,
	    kIOSurfaceBytesPerRow, kIOSurfacePixelFormat };
	const int values[] = { W, H, 4, W * 4, 0x42475241 };
	for (unsigned i = 0; i < sizeof(keys) / sizeof(keys[0]); ++i) {
		CFNumberRef n = CFNumberCreate(NULL, kCFNumberIntType, values + i);
		CHECK(n);
		CFDictionarySetValue(props, keys[i], n);
		CFRelease(n);
	}
	IOSurfaceRef s = IOSurfaceCreate(props);
	CFRelease(props);
	CHECK(s && IOSurfaceGetWidth(s) == W && IOSurfaceGetHeight(s) == H);
	CHECK(IOSurfaceGetBytesPerRow(s) == 4 * W && IOSurfaceGetAllocSize(s) >= 4 * W * H);
	printf("mesa-test: IOSurface %u %dx%d BGRA stride %zu\n", IOSurfaceGetID(s), W, H, IOSurfaceGetBytesPerRow(s));
	return s;
}

static void
pixels(IOSurfaceRef s, unsigned pass, int initialize)
{
	unsigned flags = initialize ? 0 : kIOSurfaceLockReadOnly;
	CHECK(IOSurfaceLock(s, flags, NULL) == 0);
	uint32_t *p = IOSurfaceGetBaseAddress(s);
	CHECK(p);
	unsigned bad = 0;
	for (unsigned i = 0; i < W * H; ++i) {
		unsigned x = i % W, y = i / W;
		uint32_t rgb = (x << 16) | (y << 8) | ((x ^ y) & 255);
		for (unsigned j = 0; j < pass; ++j)
			rgb = ((rgb << 8) & 0xffffff) | (rgb >> 16);
		uint32_t expected = 0xff000000 | rgb;
		if (initialize) {
			p[i] = initialize == 1 ? expected : 0xfeedface;
		} else if (p[i] != expected && ++bad == 1) {
			printf("mesa-test: (%u,%u) %08x expected %08x\n", x, y, p[i], expected);
		}
	}
	CHECK(IOSurfaceUnlock(s, flags, NULL) == 0);
	if (!initialize)
		printf("mesa-test: pass %u surface %u mismatches %u/%d\n", pass, IOSurfaceGetID(s), bad, W * H);
	CHECK(!bad);
}

static GLuint
shader(GLenum stage, const char *src)
{
	GLuint sh = glCreateShader(stage);
	GLint ok = 0;
	glShaderSource(sh, 1, &src, NULL);
	glCompileShader(sh);
	glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
	if (!ok) {
		char log[512] = {0};
		glGetShaderInfoLog(sh, sizeof(log), NULL, log);
		printf("mesa-test: shader %s\n", log);
	}
	CHECK(ok);
	return sh;
}

int
main(void)
{
	setbuf(stdout, NULL);
	printf("mesa-test: starting %s\n", hakios_gl_library());
	/* The A730 service currently supports direct rendering on BR. */
	CHECK(!setenv("FD_MESA_DEBUG", "sysmem,nobin,noubwc,notile", 1));
	struct hakios_gl *ctx = hakios_gl_create(2);
	CHECK(ctx && hakios_gl_make_current(ctx));
	const char *renderer = (const char *)glGetString(GL_RENDERER);
	CHECK(renderer);
	printf("mesa-test: %s / %s / %s\n", glGetString(GL_VENDOR), renderer, glGetString(GL_VERSION));
	/* Mesa 25.0.7 names chip 0x07030002 FD725 (Adreno 730v3). */
	CHECK(strstr(renderer, "FD725") || strstr(renderer, "FD730"));
	IOSurfaceRef surfaces[2] = {surface(), surface()};
	CHECK(IOSurfaceGetID(surfaces[0]) != IOSurfaceGetID(surfaces[1]));
	GLuint tex[2], fbo;
	glGenTextures(2, tex);
	for (int i = 0; i < 2; ++i) {
		pixels(surfaces[i], 0, i + 1);
		glBindTexture(GL_TEXTURE_2D, tex[i]);
		CHECK(hakios_gl_surface_texture(ctx, IOSurfaceGetID(surfaces[i])));
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	}
	printf("mesa-test: both imports ready\n");
	GLuint program = glCreateProgram();
	GLuint vs = shader(GL_VERTEX_SHADER,
	    "attribute vec2 pos; varying highp vec2 uv; void main(){"
	    "gl_Position = vec4(pos,0.,1.); uv = pos * .5 + .5; }");
	GLuint fs = shader(GL_FRAGMENT_SHADER,
	    "precision highp float; varying highp vec2 uv; uniform sampler2D img;"
	    "void main(){ gl_FragColor = texture2D(img,uv).gbra; }");
	glAttachShader(program, vs);
	glAttachShader(program, fs);
	glBindAttribLocation(program, 0, "pos");
	glLinkProgram(program);
	GLint ok = 0;
	glGetProgramiv(program, GL_LINK_STATUS, &ok);
	CHECK(ok);
	glUseProgram(program);
	glUniform1i(glGetUniformLocation(program, "img"), 0);
	glDeleteShader(vs);
	glDeleteShader(fs);
	glDisable(GL_DITHER);
	glViewport(0, 0, W, H);
	const GLfloat quad[] = {-1,-1, 1,-1, -1,1, 1,1};
	glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
	glEnableVertexAttribArray(0);
	glGenFramebuffers(1, &fbo);
	glBindFramebuffer(GL_FRAMEBUFFER, fbo);
	for (unsigned pass = 1; pass <= 3; ++pass) {
		unsigned dst = pass & 1;
		glBindTexture(GL_TEXTURE_2D, tex[dst ^ 1]);
		glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex[dst], 0);
		CHECK(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
		CHECK(glGetError() == GL_NO_ERROR);
		printf("mesa-test: draw %u\n", pass);
		glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
		glFinish();
		CHECK(glGetError() == GL_NO_ERROR);
		pixels(surfaces[dst], pass, 0);
	}
	glDeleteFramebuffers(1, &fbo);
	glDeleteTextures(2, tex);
	glDeleteProgram(program);
	CHECK(hakios_gl_make_current(NULL));
	hakios_gl_destroy(ctx);
	CFRelease(surfaces[0]);
	CFRelease(surfaces[1]);
	printf("mesa-test: PASS\n");
	return 0;
}
