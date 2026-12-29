//
//  DJI RC Bridge
//
//  Owns the virtual HID gamepad. macOS only hands a virtual HID device to a
//  process signed with com.apple.developer.hid.virtual.device, and a managed
//  entitlement like that is only honoured when a matching provisioning profile
//  is embedded in an app bundle — which is why this is a separate Xcode target
//  rather than something the Python app does itself.
//
//  Protocol: 17-byte HID input reports arrive on stdin, back to back, and are
//  forwarded to the virtual device untouched. Status lines go to stdout so the
//  parent can tell whether the device came up.
//
//  Report layout (little-endian), matching src/gamepad_macos.py:
//      u8  report id (always 1)
//      u16 left x, left y, right x, right y    sticks, 0...65535, down is 65535
//      u16 left, right                         triggers, 0...1023
//      u8  hat                                 D-pad, 0 = released, 1 = up, clockwise
//      u16 buttons                             bit mask, see BUTTON_BITS
//      u8  share button                        always 0
//

import CoreHID
import Foundation

let reportSize = 17

/// Input report of an Xbox Wireless Controller; REPORT_DESCRIPTOR in
/// src/gamepad_macos.py is the same and says why.
let reportDescriptor: [UInt8] = [
    0x05, 0x01,                    // Usage Page (Generic Desktop)
    0x09, 0x05,                    // Usage (Game Pad)
    0xA1, 0x01,                    // Collection (Application)
    0x85, 0x01,                    //   Report ID (1)
    0x09, 0x01,                    //   Usage (Pointer)
    0xA1, 0x00,                    //   Collection (Physical)
    0x09, 0x30,                    //     Usage (X)
    0x09, 0x31,                    //     Usage (Y)
    0x15, 0x00,                    //     Logical Minimum (0)
    0x27, 0xFF, 0xFF, 0x00, 0x00,  //     Logical Maximum (65535)
    0x95, 0x02,                    //     Report Count (2)
    0x75, 0x10,                    //     Report Size (16)
    0x81, 0x02,                    //     Input (Data, Var, Abs)
    0xC0,                          //   End Collection
    0x09, 0x01,                    //   Usage (Pointer)
    0xA1, 0x00,                    //   Collection (Physical)
    0x09, 0x32,                    //     Usage (Z)  - right stick X
    0x09, 0x35,                    //     Usage (Rz) - right stick Y
    0x15, 0x00,                    //     Logical Minimum (0)
    0x27, 0xFF, 0xFF, 0x00, 0x00,  //     Logical Maximum (65535)
    0x95, 0x02,                    //     Report Count (2)
    0x75, 0x10,                    //     Report Size (16)
    0x81, 0x02,                    //     Input (Data, Var, Abs)
    0xC0,                          //   End Collection
    0x05, 0x02,                    //   Usage Page (Simulation)
    0x09, 0xC5,                    //   Usage (Brake) - left trigger
    0x15, 0x00,                    //   Logical Minimum (0)
    0x26, 0xFF, 0x03,              //   Logical Maximum (1023)
    0x95, 0x01,                    //   Report Count (1)
    0x75, 0x0A,                    //   Report Size (10)
    0x81, 0x02,                    //   Input (Data, Var, Abs)
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x00,                    //   Logical Maximum (0)
    0x75, 0x06,                    //   Report Size (6)
    0x95, 0x01,                    //   Report Count (1)
    0x81, 0x03,                    //   Input (Const) - padding
    0x05, 0x02,                    //   Usage Page (Simulation)
    0x09, 0xC4,                    //   Usage (Accelerator) - right trigger
    0x15, 0x00,                    //   Logical Minimum (0)
    0x26, 0xFF, 0x03,              //   Logical Maximum (1023)
    0x95, 0x01,                    //   Report Count (1)
    0x75, 0x0A,                    //   Report Size (10)
    0x81, 0x02,                    //   Input (Data, Var, Abs)
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x00,                    //   Logical Maximum (0)
    0x75, 0x06,                    //   Report Size (6)
    0x95, 0x01,                    //   Report Count (1)
    0x81, 0x03,                    //   Input (Const) - padding
    0x05, 0x01,                    //   Usage Page (Generic Desktop)
    0x09, 0x39,                    //   Usage (Hat Switch) - D-pad
    0x15, 0x01,                    //   Logical Minimum (1)
    0x25, 0x08,                    //   Logical Maximum (8)
    0x35, 0x00,                    //   Physical Minimum (0)
    0x46, 0x3B, 0x01,              //   Physical Maximum (315)
    0x66, 0x14, 0x00,              //   Unit (Degrees)
    0x75, 0x04,                    //   Report Size (4)
    0x95, 0x01,                    //   Report Count (1)
    0x81, 0x42,                    //   Input (Data, Var, Abs, Null)
    0x75, 0x04,                    //   Report Size (4)
    0x95, 0x01,                    //   Report Count (1)
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x00,                    //   Logical Maximum (0)
    0x35, 0x00,                    //   Physical Minimum (0)
    0x45, 0x00,                    //   Physical Maximum (0)
    0x65, 0x00,                    //   Unit (None)
    0x81, 0x03,                    //   Input (Const) - padding
    0x05, 0x09,                    //   Usage Page (Button)
    0x19, 0x01,                    //   Usage Minimum (Button 1)
    0x29, 0x0F,                    //   Usage Maximum (Button 15)
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x01,                    //   Logical Maximum (1)
    0x75, 0x01,                    //   Report Size (1)
    0x95, 0x0F,                    //   Report Count (15)
    0x81, 0x02,                    //   Input (Data, Var, Abs)
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x00,                    //   Logical Maximum (0)
    0x75, 0x01,                    //   Report Size (1)
    0x95, 0x01,                    //   Report Count (1)
    0x81, 0x03,                    //   Input (Const) - padding
    0x05, 0x0C,                    //   Usage Page (Consumer)
    0x0A, 0xB2, 0x00,              //   Usage (Record) - Share button
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x01,                    //   Logical Maximum (1)
    0x95, 0x01,                    //   Report Count (1)
    0x75, 0x01,                    //   Report Size (1)
    0x81, 0x02,                    //   Input (Data, Var, Abs)
    0x15, 0x00,                    //   Logical Minimum (0)
    0x25, 0x00,                    //   Logical Maximum (0)
    0x75, 0x07,                    //   Report Size (7)
    0x95, 0x01,                    //   Report Count (1)
    0x81, 0x03,                    //   Input (Const) - padding
    0xC0,                          // End Collection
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
            vendorID: 0x045E,
            productID: 0x0B23,    // why this model: PRODUCT_ID in src/gamepad_macos.py
            product: "DJI RC Virtual Gamepad",
            manufacturer: "deviver",
            versionNumber: 0x0500,
            // Of two pads with one serial, GameController drops both when either goes
            serialNumber: "DJIRCEMU-\(getpid())"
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
