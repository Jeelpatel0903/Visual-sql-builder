import * as React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import SpParameterEditor, {
  initialParameterValues,
  serialiseParameterValues,
  type ParameterEditorItem,
  type ParameterEditorValue,
} from "./sp-parameter-editor";

const parameters: ParameterEditorItem[] = [
  {
    name: "@UserDetailsId",
    dataType: "UserDetailIdList READONLY",
    required: true,
    editor: "list",
  },
  {
    name: "@Limit",
    dataType: "INT",
  },
];

function EditorHarness() {
  const [values, setValues] = React.useState<Record<string, ParameterEditorValue>>(
    () => initialParameterValues(parameters)
  );
  return (
    <>
      <SpParameterEditor
        parameters={parameters}
        objectName="dbo.ProfileMe"
        values={values}
        onValuesChange={setValues}
      />
      <output data-testid="values">
        {JSON.stringify(serialiseParameterValues(parameters, values))}
      </output>
    </>
  );
}

describe("shared stored procedure parameter editor", () => {
  beforeEach(() => window.localStorage.clear());
  afterEach(() => cleanup());

  it("uses the SP Diagram list-value workflow for profiler TVPs", () => {
    render(<EditorHarness />);

    fireEvent.change(screen.getByLabelText("List value 1"), {
      target: { value: "101" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add value" }));
    fireEvent.change(screen.getByLabelText("List value 2"), {
      target: { value: "202" },
    });
    fireEvent.change(screen.getByLabelText("Value for @Limit"), {
      target: { value: "25" },
    });

    expect(screen.getByTestId("values")).toHaveTextContent(
      '{"@UserDetailsId":["101","202"],"@Limit":"25"}'
    );
  });
});
