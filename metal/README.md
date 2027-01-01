# Metal через Arcturus Engine

Для [композиции интерфейса в backboardd](CoreAnimation.md) используется
другой малый диск из той же сборки. Ниже описан автономный тест API.

На Nothing Phone (2) A065 с 12 ГиБ и Darwin 27.2 проверен системный API Metal.
[Клиент](probe.m) вызывает `MTLCreateSystemDefaultDevice()`. Metal читает
свойства IOAcceleratorES и загружает класс `ArcturusDevice` из плагина.
Клиент связан только с системными фреймворками. Он создаёт очередь, библиотеку,
вычислительный и два графических конвейера через Metal. Результат читается
из памяти. Изображения теста на экране нет.

Параметр `metal_only=metal-test` заменяет обычный список процессов плагина
на время запуска. В частности, `backboardd` продолжает программную отрисовку.
`metal_strict=1` делает отказ при записи команды ошибкой всего буфера.
Эти параметры используются только при тестировании. Штатный профиль
`pong_darwin` не менялся.

## Сборка

Подготовьте [окружение Arcturus](../arcturus/README.md#сборка), четыре
файла GPU, [USB-загрузчик для 12 ГиБ и образы Darwin](../BUILDING.md#darwin-на-a065-с-12-гиб).
Команды выполняются из общего каталога репозиториев.

```sh
export HAKIOS_DEVICES="$PWD/hakios-pong"
export DARWIN_SDK="$PWD/local/sdks/iPhoneOS16.5.sdk"
export BENCH_KERNEL="$PWD/xnu-12377-hakios/BUILD/obj/mach.development.bcm2837"
make -C hakios-xnu-kernel kernel-check
hakios-pong/metal/build.sh
export BENCH_RAMDISK="$PWD/hakios-pong/build/metal/metal.apfs"
python3 hakios-pong/check.py --darwin ios27/system27-static.apfs \
  "$BENCH_RAMDISK" ios27/DeviceTree.bin
```

[Скрипт](build.sh) вызывает `darwin/userland/arcturus.sh` из дерева ядра
и собирает отдельный малый том APFS. Для сборки без загрузки архива Mesa
задайте `MESA_ARCHIVE` с путём к `mesa-25.0.7.tar.xz`. Плагин находится в
`/hakios/lib/ArcturusEngine.bundle`. В System уже есть ссылка
`/System/Library/Extensions/HakiosMetal.bundle` на `/hakios/lib/HakiosMetal.bundle`.
В малом томе это имя указывает на каталог плагина.

[Упаковщик MTLB](library.py) использует четыре AIR-модуля проекта из
`graphics/arcturus/validation/fixtures`. Metal загружает их через
`newLibraryWithURL:error:`, Arcturus компилирует программы на телефоне.
Для этого теста достаточно прежнего System без системных библиотек шейдеров.
Поддержка компиляции исходного текста MSL здесь не проверяется.

## Запуск из RAM

Начните в штатном bootloader. Дождитесь инициализации USB. Перед передачей
System проверьте ответ `board: pong`. Дождитесь подтверждения объёма от
`bench ramdisk` перед запуском XNU.

```sh
export BENCH_BOARD=pong BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_darwin_defconfig"
export BENCH_IDENTITY="$PWD/ios27/identity.bin" BENCH_HOME=fastboot
fastboot boot hakios-pong/build/large-memory/pong-usb.img
sleep 7
fastboot -s xnuloader getvar board
hakios-xnu-kernel/bench ramdisk "$PWD/ios27/system27-static.apfs"
BENCH_SECS=32 BENCH_FOLLOW=2 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="gpu=1 metal=1 metal_only=metal-test metal_strict=1 gpu_log=1 hv_wdt_log=1 msgbuf=524288" \
  hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
fastboot getvar product
fastboot getvar is-userspace
```

Ожидаются `result: returned`, затем `taro` и `no`. Для [проверки](verify.py)
подставьте имя полного журнала своего запуска.

```sh
python3 hakios-pong/metal/verify.py hakios-xnu-kernel/logs/225546-run.log
```

## Проверка на A065

В `225546-run.log` с семью ядрами XNU прошли 35 проверок драйвера.
Процесс `metal-test` получил `ArcturusDevice`, Adreno 730v3 (`0x07030002`).
Он загрузил четыре функции и импортировал две разные IOSurface BGRA8 64×64.
При запросе частной текстуры 256×256 плагин выделил общую память. Полная
семантика `MTLStorageModePrivate` не реализована. GMEM и UBWC на этой ревизии
отключены.

| Команда Metal | Слов PM4 | Результат |
| --- | ---: | --- |
| Отрисовка двух треугольников | 673 | 4096 пикселей в пределах допуска RGB ±1, альфа 255 |
| Вычисление `fill_id` | 170 | 4096 точных значений, аргумент и контрольное слово целы |
| Чтение первой IOSurface как текстуры во вторую | 690 | 4096 точных совпадений |

CPU читает пиксели после третьей команды. [Эталон](../arcturus/reference.h)
общий с тестом C API. Все три буфера получили статус `Completed`.
Драйвер сообщил `shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6`.
XNU вернулся без паники. В журнале есть два завершения `mobileactivationd`
по сигналу 6, как и в запусках `223652` и `224048` с `metal=0`.

При первой передаче System USB-загрузчик перестал отвечать, на телефоне
появился minidump ещё до запуска XNU. Причина не установлена. После
аппаратного перезапуска и паузы на инициализацию USB загрузчик принял
4086 МиБ за 149 секунд. Сам тест занял 32 секунды.
