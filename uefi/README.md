# Mu-Silicium для Pong

Здесь собирается экспериментальный образ для шага 5 из `Documentation/porting-checklist.md`. В нём Mu-Silicium, `loader.efi` с тестовой идентификацией и команда ожидать USB. Ядро XNU и диск в этот образ не входят. Сборка не обращается к телефону.

## Исходники и инструменты

Начните в каталоге, содержащем `hakios-pong` и `hakios-xnu-kernel`. Для текущего описания платы и чтения батареи нужен коммит ядра `5be49fc5` или новее. Проверенная версия [uefi-pong](https://github.com/xirthas/uefi-pong) с обработчиком перезагрузки — `ff57bab`. Для генерации таблиц плат прошивка не нужна.

Для новой рабочей копии получите исходники и следуйте [инструкции подготовки Mu](https://github.com/xirthas/uefi-pong/blob/b7549724f87493ca7ed06ce0dbbc0282874d252a/README.md). На машине с уже подготовленной копией перейдите к повторной сборке.

```sh
git clone https://github.com/xirthas/uefi-pong.git
git -C uefi-pong checkout --detach ff57bab18212d7f1e86886f0668884988e03ac59
```

Из [Device-Binaries](https://github.com/Project-Silicium/Device-Binaries/tree/8a0af9f69b01d126f016753f8909bf2d5b4ed3b0/pong) используется только каталог `pong/`. Допустима разреженная рабочая копия подмодуля. Источник драйверов указан как `Pong_V3.0-250506-1805`. На A065 с `B4.1-261014-1615` проверен путь до USB-загрузчика. Остальные драйверы требуют отдельных тестов.

## Повторная сборка

```sh
. uefi-pong/.venv/bin/activate
# Если iasl распакован локально
export PATH="$PWD/local/usr/bin:$PATH"
export HAKIOS_DEVICES="$(realpath hakios-pong)"
python hakios-pong/uefi/build.py
hakios-xnu-kernel/tools/boards.py doctor pong
```

Сценарий сверяет адреса и размеры FD и XNUP, затем запускает `build_uefi.py -d pong --firmware-only` в соседнем репозитории. Прошивка собирается в `uefi-pong/Build/pongPkg/RELEASE_CLANGPDB/FV/`. Патчи Mu применяются к копиям пакетов в `uefi-pong/Build/MuOverlay/`. Подмодуль Microsoft остаётся без правок.

Результат — `hakios-pong/build/pong-usb.img`. Сценарий также устанавливает `SILICIUM_UEFI.fd`, `BootShim.bin` и `device-tree.dtb` в `hakios-xnu-kernel/firmware/pong/uefi/`. Эти файлы, образ и vendor-драйверы не публикуются в Git.

Для [Darwin на A065 с 12 ГиБ](../BUILDING.md#darwin-на-a065-с-12-гиб)
есть отдельный вариант `python hakios-pong/uefi/build.py --large-memory`.
Он помещает USB-образ в `hakios-pong/build/large-memory/pong-usb.img`.
Сначала пересоберите XNU с коммитом `919a24a3` и используйте профиль
`pong_darwin`. Старое ядро и запуск с прежним размером резерва компрессора
для этого образа не подходят. Обычная сборка сохраняет ограничение 7,75 ГиБ.

- В сборку входит Android DTB из `Resources/DTBs/pong.dts`. Его `qcom,msm-id` и `qcom,board-id` сверены с A065. Отдельное дерево Linux для DtPlatformDxe в выбранной ревизии отсутствует. Этот модуль, компоненты UniXNU, DarwinBoot и путь через initrd исключены из образа.
- BootShim переносит FD в `[0xa7100000, 0xa7400000)` и XNUP в `[0xb0000000, 0xb4000000)`. Чтобы не затереть исполняемые инструкции при перекрытии, он переносит код копирования в свободную страницу резерва. Последние 4096 байт XNUP оставляет свободными `mkboot.py`. Mu получает для XNUP дескриптор `EfiReservedMemoryType`.
- После подготовки консоли BootManagerLib проверяет размеры всех записей и вызывает `LoadImage` и `StartImage` для `loader.efi` из RAM. Сценарий проверяет наличие в FV имён загрузчика и области памяти, а также GUID USB Qualcomm. Это статическая проверка.
- Образ Android v4 без подписи содержит `gzip(BootShim + FD + XNUP + выравнивание) + DTB` и фиктивный ramdisk. Сборка читает образ обратно и сверяет все части. Старый скрипт Mu добавляет пустой блок подписи в 4 КиБ. Проверенный системный `mkbootimg` без ключа и упаковщик HakiOS задают нулевой размер подписи.

## Проверки на ПК

```sh
python3 uefi-pong/tests/test_shim.py hakios-pong/build/pong-usb.payload
git -C uefi-pong status --short --ignore-submodules=none
git -C uefi-pong/Mu_Basecore status --short
```

QEMU исполняет собранный BootShim с тестовым FD и реальным XNUP. Тест сравнивает содержимое обеих областей, в том числе при перекрытии, и проверяет отказ на испорченных заголовках. C-тест использует тот же парсер, который компилируется в BootManagerLib. Для проверки самого загрузчика через OpenDuet есть [отдельный сценарий](../BUILDING.md#загрузчик-в-qemu). Эти тесты не исполняют Mu на SoC телефона.

## Результаты на A065

На Nothing Phone (2) с Android `B4.1-261014-1615` штатный загрузчик ответил `product: taro` и `unlocked: yes`. Передача и временная загрузка `pong-usb.img` завершились с `OKAY`. После повторного подключения USB появился `xnuloader`. Команда `fastboot getvar board` вернула `pong`.

Из лога `oem log` и карты `oem memmap` получены следующие строки.

```text
display 1080 x 2412 at b8000000
platform pong
usb: started
  b0000000 - b4000000  type 0  64 MB
  b8000000 - bab00000  type 0  43 MB
```

Обе области зарезервированы. Первая содержит XNUP, вторая — кадровый буфер. Вход в загрузчик произошёл на EL1 с частотой системного таймера 19,2 МГц. Строка POCO X5 Pro в шапке задана в `arch/arm64/boot/src/console.c`. Выбор платформы подтверждают строка `platform pong` и ответ по USB.

Испытан образ SHA-256 `b73f756d5436a6c7d8d99daef68d62e677aae230564d8000888680655226d21f`. Ядро XNU в этом тесте не запускалось. После 180 секунд без команд хоста загрузчик перестаёт обслуживать watchdog, и возможна автоматическая перезагрузка.

## Перезагрузка в штатный fastboot

В ранней сборке `b754972` команда `fastboot reboot bootloader` отвечала `OKAY`, но Pong
загружал Android. В Mu обработчик `BootReasonDxe` перед сбросом PSCI передаёт PMK8350
код 2 через поле `restart_reason` из дерева Android. Сборщик сверяет это поле в DTB Mu.
Команда `check.py --dtb` проверяет ту же связь в дереве работающего Android.

После возврата ядра в USB-загрузчик выполните

```sh
fastboot -s xnuloader getvar board   # pong
fastboot -s xnuloader reboot bootloader
# Дождитесь повторного подключения телефона по USB
fastboot getvar product              # taro
fastboot getvar is-userspace         # no
```

На A065 проверены переход в штатный fastboot, повторная временная загрузка того же образа
и возврат в Android командой `fastboot -s xnuloader reboot`. SHA-256 проверенного образа
с обработчиком — `235c030f6e142fb186838431c8b14f0b46d1e509afc4c2751a104122c9aef4aa`.
Для перехода на новую версию нужно заново собрать и временно загрузить `pong-usb.img`.
Обновление файлов на компьютере не меняет уже работающий загрузчик.

## Первый запуск на A065

При загрузке экспериментальной прошивки возможны зависание или перезагрузка. `fastboot boot` не прошивает раздел. При этом у запущенной прошивки есть доступ к UFS, а загрузчик может писать в раздел `logdump`, если он существует. Образ предназначен только для временной загрузки на Pong с разблокированным загрузчиком.

В режиме загрузчика телефона проверьте `fastboot getvar product`. Ожидается `taro`. Это имя платформы используют и другие модели. Только на подтверждённом Nothing Phone (2) выполните из рабочего каталога

```sh
fastboot boot hakios-pong/build/pong-usb.img
```

Когда USB подключится заново, проверьте `fastboot getvar board`. Если загрузчик ответил `pong`, можно получить лог.

```sh
fastboot oem log && fastboot get_staged hakios-pong/build/pong.log
tr -d '\000' < hakios-pong/build/pong.log
```

Проверьте строки `display 1080 x 2412 at b8000000`, `platform pong` и `usb: started`. Только лог телефона подтверждает шаг 5. Если определилась другая плата, не запускайте ядро.

**Для первого теста используйте готовый образ.** При самостоятельном запуске из Android `./bench log` пересобирает образ из `arch/arm64/boot/loader.efi`. По умолчанию тот ищет XNUP в области TZApps по адресу `0xf0000000`. Сценарий порта собирает загрузчик в отдельный каталог `hakios-pong/build/` и не заменяет файл ядра. Перед использованием `bench` для самостоятельной загрузки соберите его экземпляр с теми же параметрами.

```sh
(
    cd hakios-xnu-kernel
    export HAKIOS_DEVICES="$(realpath ../hakios-pong)"
    LOADER_IDENTITY="$(realpath ../hakios-pong/build/placeholder.h)" \
    LOADER_CFLAGS="-DPAYLOAD_BASE=0xb0000000ULL -DPAYLOAD_MAX_SIZE=0x4000000ULL" \
        arch/arm64/boot/build.sh
    cmp arch/arm64/boot/loader.efi ../hakios-pong/build/loader.efi
)
```
