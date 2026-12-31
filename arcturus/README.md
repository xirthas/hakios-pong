# Arcturus Engine на Adreno 730v3

[Клиент](probe.cpp) запускается через launchd в Darwin 27.2 на A065 с 12 ГиБ.
Он открывает HakiosGPU через C API Arcturus, компилирует тестовые AIR-модули
на телефоне и отправляет команды GPU через IOKit. Все проверки идут вне
экрана. Вывод SpringBoard по-прежнему программный (`metal=0`).

Для Gen7 в движке адаптированы команды PM4 и работа с дескрипторами из
[Vermeer](https://github.com/akusind672-del/hakios-vermeer/tree/ee3ededf66461cf3d9e588b6598bc189a8b74b6f/graphics/arcturus)
под лицензией MIT. Ревизии `0x07030002` соответствует FD725 в Mesa 25.0.7.
Движок выбирает таблицу регистров и цель компилятора по идентификатору GPU.
На этой ревизии используется прямая запись в системную память. GMEM и UBWC
отключены. Системный клиент Metal и композитор в тест не входят.

## Сборка

Нужны совместимые версии обоих репозиториев, [окружение сборки Mesa](../mesa/README.md#сборка),
четыре файла GPU, [USB-загрузчик для 12 ГиБ](../BUILDING.md#darwin-на-a065-с-12-гиб),
оба подготовленных тома APFS и `identity.bin`. Выполните из общего каталога
репозиториев. Для локального архива задайте `MESA_ARCHIVE` с путём к
`mesa-25.0.7.tar.xz`.

```sh
export HAKIOS_DEVICES="$PWD/hakios-pong"
export DARWIN_SDK="$PWD/local/sdks/iPhoneOS16.5.sdk"
export BENCH_KERNEL="$PWD/xnu-12377-hakios/BUILD/obj/mach.development.bcm2837"
make -C hakios-xnu-kernel kernel-check
hakios-pong/arcturus/build.sh
export BENCH_RAMDISK="$PWD/hakios-pong/build/arcturus/arc.apfs"
python3 hakios-pong/check.py --darwin ios27/system27-static.apfs \
  "$BENCH_RAMDISK" ios27/DeviceTree.bin
```

[Сборка](build.sh) использует AIR, NIR и IR3 из сборки Mesa для arm64e.
Для совместимости с iOS используются заголовки libc++ из SDK. Тест статически
линкуется с Arcturus и компилятором. [Упаковщик](../mesa/image.py) создаёт
отдельную копию малого тома с заданием `/hakios/bin/arc-test` без OSMesa.
Образ System остаётся прежним.

## Запуск из RAM

Начните в штатном bootloader. Перед передачей System проверьте `board: pong`.
Профиль `pong_darwin` отдаёт XNU семь ядер, CPU0 обслуживает USB.

```sh
export BENCH_BOARD=pong BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_darwin_defconfig"
export BENCH_IDENTITY="$PWD/ios27/identity.bin" BENCH_HOME=fastboot
fastboot boot hakios-pong/build/large-memory/pong-usb.img
fastboot -s xnuloader getvar board
hakios-xnu-kernel/bench ramdisk "$PWD/ios27/system27-static.apfs"
BENCH_SECS=32 BENCH_FOLLOW=2 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="gpu=1 metal=0 gpu_log=1 hv_wdt_log=1 msgbuf=524288" \
  hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
fastboot getvar product
fastboot getvar is-userspace
```

Ожидаются `taro` и `no`. Для [проверки](verify.py) передайте полный файл
из строки `result:`, подставив время своего запуска вместо `224048`.

```sh
python3 hakios-pong/arcturus/verify.py hakios-xnu-kernel/logs/224048-run.log
```

## Результаты на телефоне

В первом запуске чтение AIR остановилось до отправки задания на записи
GUIDLIST из LLVM 23. После обновления парсера прошли отрисовка и вычисление
(`223652-run.log`). В полном запуске (`224048-run.log`) прошли 35 проверок
драйвера, один процесс импортировал две разные IOSurface BGRA8 64×64.

| Задание | Слов PM4 | Проверка на CPU |
| --- | ---: | --- |
| 1. Два треугольника с интерполяцией цвета | 661 | 4096 пикселей, отклонение RGB до 1, альфа 255 |
| 2. `fill_id`, 64 группы по 64 потока | 158 | 4096 точных значений, контрольное слово и аргумент целы |
| 3. Выборка из первой поверхности во вторую | 678 | 4096 точных совпадений при фильтрации ближайшего соседа |

Между отрисовкой и выборкой CPU не читает пиксели первой поверхности.
Результат обеих проверяется после третьего задания. Все три задания
завершились со статусом 4, число ошибок равно нулю. Драйвер сообщил
`shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6`.
XNU вернулся в загрузчик без паники.
