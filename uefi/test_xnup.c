// Host tests for the parser used in BootManagerLib.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t UINT8;
typedef uint32_t UINT32;
typedef size_t UINTN;
typedef char CHAR8;
typedef void VOID;
typedef int EFI_STATUS;
#define STATIC static
#define EFI_SUCCESS 0
#define EFI_NOT_FOUND 1
#define EFI_BAD_BUFFER_SIZE 2
#define EFI_COMPROMISED_DATA 3
#define SIGNATURE_32(a,b,c,d) ((a) | ((b)<<8) | ((c)<<16) | ((d)<<24))
#define ALIGN_VALUE(x,n) (((x)+(n)-1)&~((UINTN)(n)-1))
#define AsciiStrCmp strcmp

static UINT32 ReadUnaligned32(const UINT32 *ptr) {
    UINT32 n;
    memcpy(&n, ptr, sizeof(n));
    return n;
}
#include "Xnup.h"

int main(void) {
    static UINT8 data[1024 * 1024];
    UINTN n = fread(data, 1, sizeof(data), stdin);
    VOID *app;
    UINTN size;
    assert(n > 104 && n < sizeof(data));
    assert(FindLoader(data, n, &app, &size) == EFI_SUCCESS);
    assert(app == data + 32 && size > 2 && !memcmp(app, "MZ", 2));
    assert(size == ReadUnaligned32((UINT32 *)(data + 24)));
    assert(FindLoader(data, n - 1, &app, &size) == EFI_BAD_BUFFER_SIZE);
    assert(FindLoader(data, 7, &app, &size) == EFI_NOT_FOUND);
    data[n - 24] = 'x';
    assert(FindLoader(data, n, &app, &size) == EFI_COMPROMISED_DATA);
    data[n - 24] = 0;
    memcpy(data + n - 64, "loader.efi", 11); // replace the usb entry
    assert(FindLoader(data, n, &app, &size) == EFI_COMPROMISED_DATA);
    memset(data + 24, 0xff, 4);
    assert(FindLoader(data, n, &app, &size) == EFI_COMPROMISED_DATA);
    puts("XNUP parser OK");
}
