STATIC
EFI_STATUS
StartLoader (UINT8 *Payload, UINTN Capacity)
{
  VOID        *Buffer;
  UINTN       Length;
  EFI_HANDLE  Child;
  EFI_STATUS  Status;

  Status = FindLoader (Payload, Capacity, &Buffer, &Length);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  Status = gBS->LoadImage (FALSE, gImageHandle, NULL, Buffer, Length, &Child);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  return gBS->StartImage (Child, NULL, NULL);
}
