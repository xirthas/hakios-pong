# Mesa Freedreno и IOSurface

Это отдельный тест для [Darwin 27.2 на A065 с 12 ГиБ](../BUILDING.md#darwin-на-a065-с-12-гиб).
Его запускает Apple launchd через задание `com.hakios.demo`. В профиле
`pong_darwin` оставлены семь ядер XNU, CPU0 обслуживает USB.
Параметр `gpu=1` включает [HakiosGPU](../BUILDING.md#постоянный-драйвер-hakiosgpu).
`metal=0` сохраняет программную отрисовку интерфейса SpringBoard.

## Сборка

Выполняйте команды из общего каталога репозиториев. Сначала подготовьте
[четыре файла GPU](../BUILDING.md#подготовка), исправленные образы
[System и малого диска](../BUILDING.md#повторная-сборка-и-запуск),
`identity.bin` и [USB-загрузчик для 12 ГиБ](../BUILDING.md#darwin-на-a065-с-12-гиб).

Для Linux нужны инструменты сборки XNU, SDK iPhoneOS 16.5, ld64 для
arm64e и ldid из Theos, LLVM, Meson, Ninja, Flex, Bison, patch, Python
с Mako, PyYAML и packaging. Пути к инструментам задаются через
`DARWIN_SDK`, `DARWIN_LD`, `LDID` и `THEOS` по правилам
`hakios-xnu-kernel/darwin/userland/env.sh`.

```sh
export HAKIOS_DEVICES="$PWD/hakios-pong"
export DARWIN_SDK="$PWD/local/sdks/iPhoneOS16.5.sdk"
export BENCH_KERNEL="$PWD/xnu-12377-hakios/BUILD/obj/mach.development.bcm2837"
make -C hakios-xnu-kernel kernel-check
hakios-pong/mesa/build.sh
export BENCH_RAMDISK="$PWD/hakios-pong/build/mesa/mesa.apfs"
python3 hakios-pong/check.py --darwin ios27/system27-static.apfs \
  "$BENCH_RAMDISK" ios27/DeviceTree.bin
```

[Скрипт](build.sh) скачивает Mesa 25.0.7 с archive.mesa3d.org и проверяет
SHA-256 из `graphics/arcturus/tools/mk-mesa.sh`. Для сборки без сети задайте
`MESA_ARCHIVE` с путём к локальному `mesa-25.0.7.tar.xz`. Для другого
исходного малого диска задайте `MESA_ROOT` вместо `ios27/root26-static.apfs`.

[Упаковщик](image.py) создаёт отдельную копию тома `hakios`, заменяет
`/etc/rc.jobs` командой запуска теста и включает только четыре нужных файла
из каталога прошивок платы. На телефоне библиотека находится по пути
`/hakios/lib/libOSMesa.8.dylib`, клиент — `/hakios/bin/mesa-test`.
Загрузчик получает малый диск вместе с ядром. Большой образ System остаётся прежним.

## Запуск из RAM

Начните из штатного bootloader. Перед передачей System проверьте ответ
`board: pong`. В этом тесте достаточно журнала. На дисплее может появиться
обычный экран загрузки Darwin.

```sh
export BENCH_BOARD=pong BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_darwin_defconfig"
export BENCH_IDENTITY="$PWD/ios27/identity.bin" BENCH_HOME=fastboot
fastboot boot hakios-pong/build/large-memory/pong-usb.img
fastboot -s xnuloader getvar board
hakios-xnu-kernel/bench ramdisk "$PWD/ios27/system27-static.apfs"
BENCH_SECS=42 BENCH_FOLLOW=2 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="gpu=1 metal=0 gpu_log=1" hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
fastboot getvar product
fastboot getvar is-userspace
```

После возврата из XNU ожидаются `taro` и `no`. Новый запуск требует новой
загрузки обоих дисков в RAM.

## Что проверяет тест

[Клиент](surface.c) использует тот же `userland/userland/src/gl_osmesa.c`,
что и адаптер EAGL проекта. В сборку входят мост `hakios-drm` и патчи
Darwin из `graphics/arcturus/tools/mesa`. [Дополнение к Mesa](ios.patch)
подключает заголовок C++ для SDK, добавляет профиль OpenGL ES с кодом
`0x38` и выбирает событие `CACHE_CLEAN` для записи номера завершения A7xx.
Выбор профиля согласован с [реализацией для Shennong](https://github.com/nokichh/hakios-xnu-kernel/blob/f17cb23c814aee4bf3a37cb9765f9acc9d7e6017/components/metal/tools/mesa/osmesa-es-profile.patch).

Mesa 25.0.7 называет ревизию `0x07030002` именем `FD725`. В таблице
`src/freedreno/common/freedreno_devices.py` это также Adreno 730v3.
Клиент отклоняет программный рендерер. Только в его процессе задано
`FD_MESA_DEBUG=sysmem,nobin,noubwc,notile`. Используются линейные буферы
в системной памяти, без GMEM, аппаратного биннинга и сжатия UBWC.

Две IOSurface размером 256 × 128 BGRA8 импортируются по ID через
`glEGLImageTargetTexture2DOES` и пользовательский клиент IOKit.
CPU записывает в первую координатный узор, во вторую — контрольное
значение. Вершинный и фрагментный шейдеры рисуют прямоугольник из двух
треугольников, переставляя каналы RGB в GBR. После каждого `glFinish`
тест блокирует целевую IOSurface для чтения и сверяет все 32 768 пикселей
через `IOSurfaceGetBaseAddress`. В следующем проходе поверхности меняются
ролями. После трёх проходов исходные цвета должны восстановиться.
В тесте нет `glReadPixels` или копирования результата на экран.

## Проверка журнала

Используйте полный файл из строки `result` после возврата в загрузчик.
Для локального запуска на A065 команда выглядела так

```sh
python3 hakios-pong/mesa/verify.py hakios-xnu-kernel/logs/125914-run.log
```

[Проверка](verify.py) требует `gpu_log=1` и рассчитана на единственный
GPU-клиент. Она сопоставляет ID обеих IOSurface с записями драйвера об
импорте для одного PID, проверяет очередь и все три результата, затем
ожидает подтверждения остановки. Строки `mesa-test: PASS` самой по себе
недостаточно.

## Результаты на A065

С ядром `19fd7b5c` и клиентом `11c6959` на семи ядрах Darwin 27.2
прошли 35 начальных проверок. В журнале `125914-run.log` процесс
`mesa-test` с PID 44 импортировал обе поверхности в GPU. Драйвер принял
три задания по 168 слов. На каждом проходе проверено 32 768 пикселей.

```text
mesa-test: freedreno / FD725 / OpenGL ES 3.2 Mesa 25.0.7
mesa-test: pass 1 surface 2 mismatches 0/32768
mesa-test: pass 2 surface 1 mismatches 0/32768
mesa-test: pass 3 surface 2 mismatches 0/32768
mesa-test: PASS
adreno7: shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6
```

Повторная сборка в новом каталоге дала другой SHA-256 динамической
библиотеки. В отдельном запуске на том же телефоне (`172505-run.log.live`)
все три прохода снова дали 98 304 совпадения из 98 304. После
`mesa-test: PASS` телефон перешёл в minidump. В этом запуске нет
подтверждения остановки GPU. Побайтовая воспроизводимость сборки
не подтверждена.

### Minidump во втором запуске

По часам ПК 31 декабря 2026 года XNU стартовал в 17:25:05 с
`loader_return_after=32 hv_wdt_pet=1`. Последняя полученная часть лога
датирована 17:25:11. В ней после отрисовки продолжалась загрузка Darwin.
Нет сообщений о таймауте GPU, ошибке SMMU или панике. В системном журнале
ПК в 17:26:21 зафиксировано отключение USB, в 17:26:39 появился Qualcomm
`05c6:900e`. В 17:27:55 снова доступен штатный bootloader.

В `arch/arm64/boot/src/run.c` загрузчик перед передачей управления XNU
задаёт watchdog таймаут 60 с. Вне запуска действует 30 с. При `bootcpu=1`
загрузчик на CPU0 пытается обслуживать таймер каждые 5 с
(`othercore_start.c`), а XNU с `hv_wdt_pet=1` — каждые 10 с
(`arch/arm64/kernel/loader_return.c`). Интервал в 70 с от последнего
снимка лога до отключения совместим со сбросом по watchdog. Время
последнего обслуживания неизвестно. Для прежнего сценария с 180 с
без команд хоста времени не хватило. Причину самого зависания по этому
журналу установить нельзя. Ответ `bench: no answer` означает потерю связи.
В этом bootloader переменные `boot-reason` и `reboot-reason` недоступны.

В журнале есть предупреждение `os_same_file_description`. На Darwin
Mesa 25.0.7 переходит к сравнению дескрипторов через `fstat`. Здесь
`hakios_drm.c` использует одно соединение с GPU и дубликаты одного
дескриптора. Работа нескольких независимых соединений не проверялась.

### Почему зависала первая отрисовка

В `125022-run.log` обе поверхности успешно импортировались, но первое
задание остановилось с `fence 0/1` и статусом `0xe00005`. Временные
метки в командном буфере (`125423-run.log`) показали последнюю запись
перед `CP_THREAD_CONTROL`. Событие завершения `CACHE_CLEAN` само по себе
зависание не устранило. Короткий тест на одном ядре воспроизвёл остановку
без Darwin и шейдеров (`125523-run.log`).

Сверены [Vermeer](https://github.com/akusind672-del/hakios-vermeer/blob/ee3ededf66461cf3d9e588b6598bc189a8b74b6f/drivers/board/adreno_vermeer.c#L3867-L3892),
[Shennong](https://github.com/nokichh/hakios-xnu-kernel/blob/f17cb23c814aee4bf3a37cb9765f9acc9d7e6017/drivers/board/adreno_a750.c#L4056-L4075)
и `drivers/gpu/msm/adreno_gen7_ringbuffer.c` Android. Для каждого
косвенного буфера команд (IB) драйвер Gen7 теперь выбирает оба потока
командного процессора, BR и BV. Внутри IB Freedreno самостоятельно
выбирает BR и отключает параллельный биннинг. Настройки регистров
Adreno 740 и 750 на A730v3 не переносились. Исправление для чтения
кадрового буфера в GMEM из [порта Shennong](https://github.com/nokichh/hakios-shennong/blob/2a8a2fcba67486f288f94544ef01c361535a7748/scripts/fix-mesa-a7xx.py)
относится к другому режиму рендеринга.

После изменения короткий тест выполнил 96 заданий (`125606-run.log`).
В обычный [GPU-клиент](../gpu-client-test.c) добавлена та же смена
потоков перед заливкой. На семи ядрах с `phone_first gpu=1`
он завершил все 768 заданий и три заливки (`172120-run.log`).
Оба прогона завершились с `idle 1 global fault 0 reset 1 detached 6`.
