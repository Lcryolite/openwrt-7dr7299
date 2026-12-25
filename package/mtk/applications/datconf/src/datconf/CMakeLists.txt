cmake_minimum_required(VERSION 3.5)

project(datconf)

OPTION(BUILD_LUA "build Lua binding" ON)
OPTION(BUILD_UCODE "build ucode binding" ON)

SET(L1_PROFILE_PATH "/etc/wireless/l1profile.dat" CACHE STRING "l1profile path")
SET(MAX_VALUE_INDEX 64 CACHE STRING "Maximum allowed value index (0 means unlimited)")

IF(NOT MAX_VALUE_INDEX MATCHES "^[0-9]+$")
	message(FATAL_ERROR "MAX_VALUE_INDEX must be a numerical value")
ENDIF()

add_subdirectory(lua)
add_subdirectory(ucode)

add_definitions(-Os -Wall -Werror -g3)

include_directories(${CMAKE_CURRENT_SOURCE_DIR}/../kvcutil)

add_library(datconf libdatconf.c)
set_target_properties(datconf PROPERTIES COMPILE_FLAGS "-fPIC -ffunction-sections -fdata-sections -DL1PROFILE_PATH=\"\\\"${L1_PROFILE_PATH}\\\"\" -DMAX_VALUE_INDEX=${MAX_VALUE_INDEX}")

add_executable(dconf datconf.c)
target_link_libraries(dconf datconf kvcutil)
set_target_properties(dconf PROPERTIES OUTPUT_NAME datconf)
set_target_properties(dconf PROPERTIES COMPILE_FLAGS "-fPIC -ffunction-sections -fdata-sections")
set_target_properties(dconf PROPERTIES LINK_FLAGS "-Wl,--gc-sections")

install(FILES libdatconf.h
	DESTINATION include
)

install(TARGETS datconf dconf
	ARCHIVE DESTINATION lib
	LIBRARY DESTINATION lib
	RUNTIME DESTINATION bin
)

