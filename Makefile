.PHONY: setup doctor validate smoke calibrate perf clean

setup:
	./bench.sh setup

doctor:
	./bench.sh doctor

validate:
	./bench.sh validate

smoke:
	./bench.sh smoke

calibrate:
	./bench.sh calibrate

perf:
	./bench.sh perf

clean:
	./bench.sh clean
