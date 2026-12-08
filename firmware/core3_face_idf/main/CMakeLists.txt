idf_component_register(SRCS "main.c" "battery.c" "face_detect.cpp" "font_cn.c" "font_big.c" "font_ok.c"
            INCLUDE_DIRS "."
            REQUIRES driver esp_driver_usb_serial_jtag esp_lvgl_port lvgl espressif__m5stack_core_s3 espressif__esp_video espressif__esp_new_jpeg espressif__esp-dl espressif__human_face_detect)
