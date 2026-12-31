// Use Metal's discovery, MTLFunction loader and encoders. This executable
// neither links the engine nor creates the plug-in class itself.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <IOSurface/IOSurfaceRef.h>
#include <stdio.h>
#include "../arcturus/reference.h"

#define CHECK(test) do { if (!(test)) { printf("metal-test: FAIL line %d %s\n", __LINE__, #test); exit(1); } } while (0)
enum { count = side * side };

static void finish(id<MTLCommandBuffer> cb, const char *label) {
    [cb commit];
    [cb waitUntilCompleted];
    printf("metal-test: %s status %lu\n", label, (unsigned long)cb.status);
    if (cb.error) printf("metal-test: error %s\n", cb.error.description.UTF8String);
    CHECK(cb.status == MTLCommandBufferStatusCompleted && !cb.error);
}

static IOSurfaceRef surface(void) {
    NSDictionary *props = @{
        (__bridge NSString *)kIOSurfaceWidth: @(side),
        (__bridge NSString *)kIOSurfaceHeight: @(side),
        (__bridge NSString *)kIOSurfaceBytesPerElement: @4,
        (__bridge NSString *)kIOSurfaceBytesPerRow: @(side * 4),
        (__bridge NSString *)kIOSurfacePixelFormat: @(0x42475241)
    };
    IOSurfaceRef s = IOSurfaceCreate((__bridge CFDictionaryRef)props);
    CHECK(s && IOSurfaceGetBytesPerRow(s) == 4 * side && IOSurfaceGetAllocSize(s) >= count * 4);
    CHECK(!IOSurfaceLock(s, 0, NULL));
    memset(IOSurfaceGetBaseAddress(s), 0x55, count * 4);
    CHECK(!IOSurfaceUnlock(s, 0, NULL));
    return s;
}

static void compute(id<MTLDevice> device, id<MTLLibrary> lib, id<MTLCommandQueue> queue) {
    NSError *error = nil;
    id<MTLFunction> fn = [lib newFunctionWithName:@"fill_id"];
    CHECK(fn && fn.functionType == MTLFunctionTypeKernel);
    id<MTLComputePipelineState> pipe = [device newComputePipelineStateWithFunction:fn error:&error];
    if (!pipe) printf("metal-test: compute pipeline %s\n", error.description.UTF8String);
    CHECK(pipe);
    id<MTLBuffer> data = [device newBufferWithLength:(count + 1) * 4 options:MTLResourceStorageModeShared];
    id<MTLBuffer> arg = [device newBufferWithLength:4 options:MTLResourceStorageModeShared];
    uint32_t *words = data.contents, *input = arg.contents;
    CHECK(words && input);
    const uint32_t seed = 0x42971u;
    *input = seed;
    words[count] = 0xfedcba98;
    id<MTLCommandBuffer> cb = [queue commandBuffer];
    id<MTLComputeCommandEncoder> enc = [cb computeCommandEncoder];
    CHECK(enc);
    [enc setComputePipelineState:pipe];
    [enc setBuffer:data offset:0 atIndex:0];
    [enc setBuffer:arg offset:0 atIndex:1];
    [enc dispatchThreadgroups:MTLSizeMake(count / 64, 1, 1) threadsPerThreadgroup:MTLSizeMake(64, 1, 1)];
    [enc endEncoding];
    finish(cb, "compute");
    unsigned bad = 0;
    for (unsigned i = 0; i < count; ++i)
        if (words[i] != i * 0x9e3779b1u + seed) ++bad;
    CHECK(*input == seed && words[count] == 0xfedcba98);
    printf("metal-test: compute mismatches %u/%d guard OK\n", bad, count);
    CHECK(!bad);
}

static void render(id<MTLDevice> device, id<MTLLibrary> lib, id<MTLCommandQueue> queue,
                   id<MTLTexture> output, id<MTLTexture> source) {
    MTLRenderPipelineDescriptor *pipeline = [MTLRenderPipelineDescriptor new];
    pipeline.vertexFunction = [lib newFunctionWithName:@"tri_color_vs"];
    pipeline.fragmentFunction = [lib newFunctionWithName:source ? @"tri_tex_fs" : @"tri_color_fs"];
    CHECK(pipeline.vertexFunction && pipeline.fragmentFunction);
    pipeline.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
    NSError *error = nil;
    id<MTLRenderPipelineState> pipe = [device newRenderPipelineStateWithDescriptor:pipeline error:&error];
    if (!pipe) printf("metal-test: render pipeline %s\n", error.description.UTF8String);
    CHECK(pipe);
    MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture = output;
    pass.colorAttachments[0].loadAction = MTLLoadActionDontCare;
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLCommandBuffer> cb = [queue commandBuffer];
    id<MTLRenderCommandEncoder> enc = [cb renderCommandEncoderWithDescriptor:pass];
    CHECK(enc);
    [enc setRenderPipelineState:pipe];
    if (source) {
        MTLSamplerDescriptor *desc = [MTLSamplerDescriptor new];
        desc.minFilter = desc.magFilter = MTLSamplerMinMagFilterNearest;
        id<MTLSamplerState> sampler = [device newSamplerStateWithDescriptor:desc];
        CHECK(sampler);
        [enc setFragmentTexture:source atIndex:0];
        [enc setFragmentSamplerState:sampler atIndex:0];
    }
    [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:6];
    [enc endEncoding];
    finish(cb, source ? "sample" : "draw");
}

static void run(void) {
    printf("metal-test: MTLCreateSystemDefaultDevice\n");
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    CHECK(device);
    NSString *className = NSStringFromClass([(id)device class]);
    printf("metal-test: %s %s\n", className.UTF8String, device.name.UTF8String);
    CHECK([className isEqualToString:@"ArcturusDevice"]);
    id<MTLCommandQueue> queue = [device newCommandQueue];
    CHECK(queue);
    NSError *error = nil;
    NSURL *url = [NSURL fileURLWithPath:@"/hakios/lib/test.metallib"];
    id<MTLLibrary> lib = [device newLibraryWithURL:url error:&error];
    if (!lib) printf("metal-test: library %s\n", error.description.UTF8String);
    CHECK(lib);
    printf("metal-test: library %lu functions\n", (unsigned long)lib.functionNames.count);
    CHECK(lib.functionNames.count == 4);
    // A private render target at this size would normally select UBWC.
    // The Gen7 backend supports linear surfaces only.
    MTLTextureDescriptor *large = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
        width:256 height:256 mipmapped:NO];
    large.storageMode = MTLStorageModePrivate;
    large.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
    id<MTLTexture> temp = [device newTextureWithDescriptor:large];
    CHECK(temp && temp.width == 256 && temp.height == 256);
    printf("metal-test: private 256x256 OK\n");
    IOSurfaceRef a = surface(), b = surface();
    printf("metal-test: IOSurfaces %u and %u\n", IOSurfaceGetID(a), IOSurfaceGetID(b));
    MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
        width:side height:side mipmapped:NO];
    desc.storageMode = MTLStorageModeShared;
    desc.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
    id<MTLTexture> src = [device newTextureWithDescriptor:desc iosurface:a plane:0];
    id<MTLTexture> dst = [device newTextureWithDescriptor:desc iosurface:b plane:0];
    CHECK(src && dst);
    render(device, lib, queue, src, nil);
    compute(device, lib, queue);
    render(device, lib, queue, dst, src);
    CHECK(!IOSurfaceLock(a, kIOSurfaceLockReadOnly, NULL));
    CHECK(!IOSurfaceLock(b, kIOSurfaceLockReadOnly, NULL));
    const uint32_t *pixels = IOSurfaceGetBaseAddress(a), *samples = IOSurfaceGetBaseAddress(b);
    unsigned bad = 0, wrong = 0;
    for (int j = 0; j < side; ++j) for (int i = 0; i < side; ++i) {
        const int x = 2 * i + 1, y = 2 * j + 1;
        uint32_t pixel = pixels[j * side + i];
        if (!matches(pixel, x, y, j > i) && !(i == j && matches(pixel, x, y, true))) ++bad;
        if (!sample_matches(pixels, samples[j * side + i], i, j)) ++wrong;
    }
    CHECK(!IOSurfaceUnlock(b, kIOSurfaceLockReadOnly, NULL));
    CHECK(!IOSurfaceUnlock(a, kIOSurfaceLockReadOnly, NULL));
    printf("metal-test: draw mismatches %u/%d sample mismatches %u/%d\n", bad, count, wrong, count);
    CFRelease(b);
    CFRelease(a);
    CHECK(!bad && !wrong);
}

int main(void) {
    setbuf(stdout, NULL);
    @autoreleasepool {
        run();
    }
    printf("metal-test: PASS\n");
    return 0;
}
