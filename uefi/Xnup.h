// XNUP is the little-endian wire format from arch/arm64/boot/mkpayload.py.
// Validate the entire list before passing a pointer into it to LoadImage.
STATIC
EFI_STATUS
FindLoader (UINT8 *Buffer, UINTN Capacity, VOID **Image, UINTN *Size)
{
  UINTN Remaining;
  UINTN Length;
  UINTN Span;
  UINT8 *Item;

  *Image = NULL;
  *Size  = 0;
  if ((Capacity < 8) || (ReadUnaligned32 ((UINT32 *)Buffer) != SIGNATURE_32 ('X', 'N', 'U', 'P'))) {
    return EFI_NOT_FOUND;
  }

  Remaining = ReadUnaligned32 ((UINT32 *)(Buffer + 4));
  if (Remaining > Capacity - 8) {
    return EFI_BAD_BUFFER_SIZE;
  }

  Item = Buffer + 8;
  while (Remaining >= 24) {
    Length = ReadUnaligned32 ((UINT32 *)(Item + 16));
    if (Item[0] == 0) {
      if ((Remaining != 24) || (Length != 0)) {
        return EFI_COMPROMISED_DATA;
      }
      return (*Image == NULL) ? EFI_NOT_FOUND : EFI_SUCCESS;
    }

    Span = ALIGN_VALUE (Length, 16);
    if ((Span > Remaining - 24) || (Item[15] != 0)) {
      return EFI_COMPROMISED_DATA;
    }
    if (AsciiStrCmp ((CHAR8 *)Item, "loader.efi") == 0) {
      if ((*Image != NULL) || (Length == 0)) {
        return EFI_COMPROMISED_DATA;
      }
      *Image = Item + 24;
      *Size = Length;
    }

    Remaining -= 24 + Span;
    Item += 24 + Span;
  }

  return EFI_COMPROMISED_DATA;
}
