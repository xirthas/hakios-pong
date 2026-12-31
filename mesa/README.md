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
  BENCH_CMDLINE="gpu=1 metal=0 gpu_log=1 msgbuf=524288" hakios-xnu-kernel/bench run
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
библиотеки. Побайтовая воспроизводимость сборки не подтверждена.

### Minidump после отрисовки

31 декабря 2026 года по часам ПК в 17:25:05 начался запуск с
`loader_return_after=32 hv_wdt_pet=1`. Последний снимок `172505-run.log.live`
получен в 17:25:11. В 17:26:21 отключился USB, в 17:26:39 появился Qualcomm
`05c6:900e`. В 17:27:55 снова был доступен штатный bootloader.

После перезапуска из RAM удалось прочитать 272 821 байт консоли XNU. Все
49 911 байт текста XNU из последнего снимка совпали с её началом.
Совпали также `epoch=1798727105` и время запуска launchd. В полном журнале
видны все три задания, 98 304 совпадения пикселей, истечение 32 секунд и
`adreno7: shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6`.
Паники XNU в нём нет. Счётчик `loader_live.heartbeat` дошёл до 4,
`loader_return_entered=1` указывает на вход в `loader_jump`. Этот флаг
выставляется **до** передачи управления. Подтверждения от CPU0 нет.

На CPU0 работает загрузчик с USB. XNU работает на остальных семи ядрах.
Пока хост видит лишь `bench: no answer`, XNU может продолжать работу.
В `arch/arm64/boot/src/run.c` запрашивается таймаут watchdog 60 с на
время работы XNU и 30 с после возврата. Загрузчик пытается обслуживать
его каждые 5 с, XNU при `hv_wdt_pet=1` сразу при запуске и затем каждые
10 с. Время последней **принятой** команды в аварийном запуске неизвестно.
Счётчик растёт и при ошибке SMC. Если команда XNU на 30-й секунде
принята и таймаут остался равен 60 с, отключение USB на 76-й секунде
слишком раннее для истечения этого таймера. Причина сброса не установлена.
Для сценария с 180 с без команд хоста времени не хватило.

Для сравнения в `173524-run.log` сохранены тот же профиль, длительность,
прошивки и размер вспомогательного APFS. В `rc.jobs` закомментирован запуск
клиента. Adreno завершил работу с `fence 0/0`. Повтор `173845-run.log`
с исходным ядром и тем же образом Mesa, что в аварийном запуске,
завершился с `fence 3/3`. Оба раза получены `result: returned` и штатный
fastboot. Идентификаторы сборок для сравнения приведены ниже.

| Файл | SHA-256 |
| --- | --- |
| Ядро запусков по 32 с | `9d90ab245cbea24eb404d31fcf2c117751c730dc57b73cd3baef2fc0cb4d705e` |
| Вспомогательный APFS с запуском Mesa | `e2ba438c5eaf03ffef9263f4a22053e26a58c1aa670e649640ff67ed5c3229b5` |

### Диагностика watchdog и длинные прогоны

С ядром `83e866d6` можно добавить `hv_wdt_log=1` к `BENCH_CMDLINE`.
Если загрузчик включил `hv_wdt_pet=1`, XNU прочитает статус Gunyah до и
после каждого планового обслуживания. Время и период обслуживания прежние.
Без этого флага дополнительных вызовов SMC нет. Для сопоставления с
Android см. `drivers/virt/gunyah/gh_virt_wdt.c` в дереве SM8475.

В `174223-run.log` за 90 с прошло девять вызовов. У всех `status 0`,
`pet 0`, после обслуживания `since 0`. Перед первым вызовом было 475,
перед остальными от 113 до 118. Это согласуется с тем, что между
вызовами XNU тот же таймер обслуживал и загрузчик. Значение
`ctl 0x80000001` оставалось постоянным. Бит 31, который драйвер Android
называет `expired`, выставлен и при успешном прогоне. По нему одному
нельзя установить причину предыдущего сброса. Хост получил 46 ответов
`getvar result` с паузами до 2,06 с, включая финальный `returned`.

В этом же запуске есть `mesa-test: PASS` и штатная остановка GPU, но
`verify.py` отклонил лог. Строки импорта из `IOLog` попадают в конец
журнала при возврате через `loader_log_append_msgbuf`. К этому моменту
в кольцевом буфере XNU остались последние 131 072 байта, начиная с
207,25 с по счётчику телефона. Первое задание было на 187,09 с.
Для длинного теста можно увеличить буфер аргументом XNU `msgbuf=524288`
(`bsd/kern/subr_log.c`).

В повторе `174716-run.log` с этим аргументом за 90 с сохранились
200 637 байт сообщений XNU, включая импорт обеих поверхностей для PID 44.
Строгая проверка `verify.py` прошла без изменений. Все девять обслуживаний
watchdog вернули ноль и обнулили счётчик. Хост получил 46 ответов и
штатный возврат. В обоих длинных запусках клиент отрисовал три кадра
в начале теста. Постоянной нагрузки на GPU в течение 90 с не было.

### Сравнение дескрипторов

В журнале есть предупреждение `os_same_file_description`. На Darwin
Mesa 25.0.7 переходит к сравнению дескрипторов через `fstat`. Здесь
`hakios_drm.c` использует одно соединение с GPU и дубликаты одного
дескриптора. Работа нескольких независимых соединений не проверялась.

### Как получить журнал после сброса

Если сохранился снимок `*.live`, оставьте копию соответствующего ядра
с символами. При тёплом перезапуске часть памяти иногда сохраняется.
Из штатного bootloader загрузите тот же USB-образ через `fastboot boot`
и выполните `bench ramdisk` из раздела запуска. Этот шаг резервирует
окно памяти для XNU. До него загрузчик отклоняет `oem peek`. Остановитесь
**до** `bench run`, иначе следующее ядро перезапишет журнал.

```sh
python3 hakios-pong/recover_log.py "$BENCH_KERNEL" \
  hakios-xnu-kernel/logs/172505-run.log.live hakios-pong/build/recovered.log
python3 hakios-pong/mesa/verify.py hakios-pong/build/recovered.log
fastboot -s xnuloader reboot bootloader
```

Замените имя снимка своим. [Утилита](../recover_log.py) читает адреса из `llvm-nm` и снимка,
проверяет `XNULIVE!` и сверяет начало журнала. Она создаёт новый файл
с правами 0600. Не публикуйте его без проверки содержимого. Восстановление
проверено после `173845-run.log`. Все 276 997 байт текста консоли после
удаления NUL совпали с полной копией в штатном ответе загрузчика.
Служебные поля в других строках кэша могут устареть. Например, после
этого успешного возврата в RAM осталось `loader_return_entered=0`.
Окончание теста по USB подтверждает только ответ `result: returned`.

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
