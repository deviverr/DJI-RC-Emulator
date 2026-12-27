//
//  DJI RC Bridge
//
//  Owns the virtual HID gamepad. macOS only hands a virtual HID device to a
//  process signed with com.apple.developer.hid.virtual.device, and a managed
//  entitlement like that is only honoured when a matching provisioning profile
//  is embedded in an app bundle — which is why this is a separate Xcode target
//  rather than something the Python app does itself.
//
//  Protocol: 13-byte HID input reports arrive on stdin, back to back, and are
//  forwarded to the virtual device untouched. Status lines go to stdout so the
//  parent can tell whether the device came up.
//
//  Report layout (little-endian), matching src/gamepad_macos.py:
//      u8  report id (always 1)
//      i16 x, y, rx, ry     sticks,   -32768...32767
//      u8  z, rz            triggers, 0...255
//      u16 buttons          bit mask, see BUTTON_BITS
//

import CoreHID
import Foundation

let reportSize = 13

/// Four 16-bit stick axes, two 8-bit triggers, 16 buttons.
let reportDescriptor: [UInt8] = [
    0x05, 0x01,        // Usage Page (Generic Desktop)
    0x09, 0x05,        // Usage (Game Pad)
    0xA1, 0x01,        // Collection (Application)
    0x85, 0x01,        //   Report ID (1)
    0x09, 0x01,        //   Usage (Pointer)
    0xA1, 0x00,        //   Collection (Physical)
    0x09, 0x30,        //     Usage (X)
    0x09, 0x31,        //     Usage (Y)
    0x09, 0x33,        //     Usage (Rx)
    0x09, 0x34,        //     Usage (Ry)
    0x16, 0x00, 0x80,  //     Logical Minimum (-32768)
    0x26, 0xFF, 0x7F,  //     Logical Maximum (32767)
    0x75, 0x10,        //     Report Size (16)
    0x95, 0x04,        //     Report Count (4)
    0x81, 0x02,        //     Input (Data, Var, Abs)
    0xC0,              //   End Collection
    0x09, 0x32,        //   Usage (Z)  — left trigger
    0x09, 0x35,        //   Usage (Rz) — right trigger
    0x15, 0x00,        //   Logical Minimum (0)
    0x26, 0xFF, 0x00,  //   Logical Maximum (255)
    0x75, 0x08,        //   Report Size (8)
    0x95, 0x02,        //   Report Count (2)
    0x81, 0x02,        //   Input (Data, Var, Abs)
    0x05, 0x09,        //   Usage Page (Button)
    0x19, 0x01,        //   Usage Minimum (Button 1)
    0x29, 0x10,        //   Usage Maximum (Button 16)
    0x15, 0x00,        //   Logical Minimum (0)
    0x25, 0x01,        //   Logical Maximum (1)
    0x75, 0x01,        //   Report Size (1)
    0x95, 0x10,        //   Report Count (16)
    0x81, 0x02,        //   Input (Data, Var, Abs)
    0xC0,              // End Collection
]

/// The device never asks us for anything, but activate() requires a delegate.
struct BridgeDelegate: HIDVirtualDeviceDelegate {
    func hidVirtualDevice(
        _ device: HIDVirtualDevice,
        receivedSetReportRequestOfType type: HIDReportType,
        id: HIDReportID?,
        data: Data
    ) async throws {}

    func hidVirtualDevice(
        _ device: HIDVirtualDevice,
        receivedGetReportRequestOfType type: HIDReportType,
        id: HIDReportID?,
        maxSize: Int
    ) async throws -> Data {
        Data()
    }
}

func emit(_ line: String) {
    FileHandle.standardOutput.write(Data((line + "\n").utf8))
}

func fail(_ line: String) -> Never {
    FileHandle.standardError.write(Data((line + "\n").utf8))
    exit(2)
}

@main
struct Bridge {
    static func main() async {
        guard #available(macOS 15, *) else {
            fail("REFUSED requires macOS 15 or later")
        }

        let properties = HIDVirtualDevice.Properties(
            descriptor: Data(reportDescriptor),
            vendorID: 0x2CA3,
            productID: 0x0001,
            product: "DJI RC Virtual Gamepad",
            manufacturer: "deviver",
            versionNumber: 0x0100,
            serialNumber: "DJIRCEMU1"
        )

        guard let device = HIDVirtualDevice(properties: properties) else {
            fail("""
                REFUSED macOS would not create the virtual HID gamepad.
                The bridge must be signed with com.apple.developer.hid.virtual.device \
                and carry a provisioning profile granting it.
                """)
        }

        await device.activate(delegate: BridgeDelegate())
        emit("READY DJI RC Virtual Gamepad")

        // Forward reports until stdin closes, which is how the parent stops us.
        // read(2) returns what is there. FileHandle.read(upToCount:) waits until
        // all the bytes asked for have arrived, which held reports back for a second.
        var chunk = [UInt8](repeating: 0, count: reportSize * 64)
        var buffer = Data()

        while true {
            let count = read(STDIN_FILENO, &chunk, chunk.count)
            if count < 0 && errno == EINTR { continue }
            guard count > 0 else { break }
            buffer.append(contentsOf: chunk[..<count])

            while buffer.count >= reportSize {
                let report = buffer.prefix(reportSize)
                buffer.removeFirst(reportSize)
                try? await device.dispatchInputReport(
                    data: Data(report),
                    timestamp: SuspendingClock.now
                )
            }
        }

        emit("STOPPED")
    }
}
