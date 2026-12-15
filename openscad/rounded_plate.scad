// Optional secondary engine. Units are millimeters.
// Render with: python -m studio.cli is not required.
//   openscad -o rounded_plate.stl rounded_plate.scad
length = 40;
width = 24;
height = 4;
radius = 3;

module rounded_plate() {
    linear_extrude(height)
        offset(r=radius)
            square([length - 2 * radius, width - 2 * radius], center=true);
}

rounded_plate();
